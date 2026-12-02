"""Shared helpers: CLI args, JSONL I/O, models, embeddings cache, prompt logging, structured calls."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from langchain_core.embeddings import Embeddings
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from config import Settings, build_settings
from prompt_loader import build_chat_prompt, build_retry_message


# ---------------------------------------------------------------- CLI
def add_common_args(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
    p.add_argument("--mock", action="store_true", help="offline mock run (fake models, results_mock/)")
    p.add_argument("--real", action="store_true", help="real run (default; only here for VS Code launch inputs)")
    p.add_argument("--limit", type=int, default=None, help="use only the first N test pairs")
    p.add_argument("--threshold", type=float, default=None, help="dedupe cosine threshold")
    return p


def settings_from_args(args: argparse.Namespace) -> Settings:
    return build_settings(mock=args.mock, limit=args.limit, dedupe_threshold=args.threshold)


def parse_step_args(description: str) -> Settings:
    return settings_from_args(add_common_args(argparse.ArgumentParser(description=description)).parse_args())


# ---------------------------------------------------------------- JSONL
def read_jsonl(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with Path(path).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    with Path(path).open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def append_jsonl(path: Path, row: dict) -> None:
    with Path(path).open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_json(path: Path) -> Any:
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, obj: Any) -> None:
    with Path(path).open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def require(path: Path, step: str) -> None:
    if not Path(path).exists():
        raise SystemExit(f"Missing {path}. Run step {step} first.")


# ---------------------------------------------------------------- selected items
def selected_pairs(s: Settings) -> tuple[list[dict], list[dict]]:
    """Test pairs (after dedupe, after --limit) and pool pairs."""
    require(s.path("dedupe.json"), "02")
    d = read_json(s.path("dedupe.json"))
    pairs = {p["pair_id"]: p for p in read_jsonl(s.path("pairs.jsonl"))}
    test = [pairs[i] for i in d["test_ids"]]
    if s.limit:
        test = test[: s.limit]
    pool = [pairs[i] for i in d["pool_ids"]]
    return test, pool


def functions_of(pair: dict) -> list[dict]:
    """The two functions of a pair as items: <pair>_vul (target 1) and <pair>_fix (target 0)."""
    base = {k: pair[k] for k in ("pair_id", "split", "cwe", "project", "commit_id")}
    return [
        {**base, "item_id": f"{pair['pair_id']}_vul", "target": 1, "func": pair["vul_func"]},
        {**base, "item_id": f"{pair['pair_id']}_fix", "target": 0, "func": pair["fix_func"]},
    ]


# ---------------------------------------------------------------- tokens
@lru_cache(maxsize=1)
def _encoder():
    import tiktoken

    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_encoder().encode(text))


# ---------------------------------------------------------------- models
def get_chat_model(s: Settings, role: str):
    model = s.generator_model if role == "generator" else s.judge_model
    if s.mock:
        from mock_models import MockChatModel

        return MockChatModel(role=role, model_name=f"mock:{model}", fake_comment=s.fake_comment,
                             prompts_file=str(s.prompts_file))
    from langchain_ollama import ChatOllama

    return ChatOllama(model=model, base_url=s.ollama_url, temperature=s.temperature,
                      format="json", num_ctx=s.num_ctx, seed=s.seed)


def model_name(llm) -> str:
    return getattr(llm, "model_name", None) or getattr(llm, "model", "unknown")


def unload_model(s: Settings, model: str) -> None:
    """Ask Ollama to free VRAM so the next 7-8B model fits (generator and judge never share the GPU)."""
    if s.mock:
        return
    import requests

    try:
        requests.post(f"{s.ollama_url}/api/generate", json={"model": model, "keep_alive": 0}, timeout=30)
    except Exception as e:  # noqa: BLE001
        print(f"(could not unload {model}: {e})")


class CachedEmbeddings(Embeddings):
    """Wraps an Embeddings object with a JSON cache on disk (key = sha256(model + text))."""

    def __init__(self, inner: Embeddings, model: str, cache_file: Path):
        self.inner, self.model, self.cache_file = inner, model, Path(cache_file)
        self.cache: dict[str, list[float]] = read_json(self.cache_file) if self.cache_file.exists() else {}

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model}\n{text}".encode("utf-8")).hexdigest()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        todo = [t for t in dict.fromkeys(texts) if self._key(t) not in self.cache]
        if todo:
            for t, v in zip(todo, self.inner.embed_documents(todo)):
                self.cache[self._key(t)] = v
            write_json(self.cache_file, self.cache)
        return [self.cache[self._key(t)] for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def get_embeddings(s: Settings) -> CachedEmbeddings:
    if s.mock:
        from mock_models import HashEmbeddings

        inner, name = HashEmbeddings(), "mock-hash"
    else:
        from langchain_ollama import OllamaEmbeddings

        inner, name = OllamaEmbeddings(model=s.embed_model, base_url=s.ollama_url), s.embed_model
    return CachedEmbeddings(inner, name, s.path("embeddings_cache.json"))


# ---------------------------------------------------------------- prompt log
def messages_to_text(messages: list[BaseMessage]) -> str:
    return "\n\n".join(f"[{m.type}]\n{m.content}" for m in messages)


def log_prompt(s: Settings, prompt_id: str, model: str, step: str, item_id: str, text: str) -> int:
    n = count_tokens(text)
    append_jsonl(s.path("prompt_log.jsonl"), {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prompt_id": prompt_id, "model": model, "step": step, "item_id": item_id,
        "token_count": n, "text": text,
    })
    return n


# ---------------------------------------------------------------- structured call (LCEL)
def unwrap_schema_echo(text: str) -> str:
    """Small models sometimes copy the JSON-schema shape and answer {"properties": {...}}.
    If the whole answer is that single wrapper, return the inner object; otherwise return text unchanged."""
    try:
        obj = json.loads(text)
    except (TypeError, ValueError):
        return text
    if isinstance(obj, dict) and list(obj) == ["properties"] and isinstance(obj["properties"], dict):
        return json.dumps(obj["properties"], ensure_ascii=False)
    return text


def run_structured(s: Settings, llm, prompt_id: str, schema: type[BaseModel], variables: dict,
                   step: str, item_id: str) -> dict:
    """prompt | log | llm | keep-raw | parser, with one retry using json_retry_note on parse failure."""
    parser = PydanticOutputParser(pydantic_object=schema)
    prompt = build_chat_prompt(s.prompts_file, prompt_id, parser)
    state: dict[str, Any] = {}

    def _log(pv):
        state["messages"] = pv.to_messages()
        state["prompt_tokens"] = log_prompt(s, prompt_id, model_name(llm), step, item_id,
                                            messages_to_text(state["messages"]))
        return pv

    def _keep_raw(msg):
        state["raw"] = msg.content  # saved exactly as the model wrote it
        return unwrap_schema_echo(msg.content)

    chain = prompt | RunnableLambda(_log) | llm | RunnableLambda(_keep_raw) | parser
    out = {"parsed": None, "raw": None, "raw_retry": None, "retried": False, "parse_ok": False,
           "error": None, "prompt_tokens": None, "seconds": None}
    t0 = time.perf_counter()
    try:
        out["parsed"] = chain.invoke(variables).model_dump()
        out["parse_ok"] = True
    except OutputParserException as e:
        out["retried"] = True
        err = str(e).splitlines()[0][:300]
        retry_msgs = [*state["messages"], AIMessage(content=state.get("raw") or ""),
                      build_retry_message(s.prompts_file, parser, err)]
        log_prompt(s, "json_retry_note", model_name(llm), step, item_id, messages_to_text(retry_msgs))
        raw2 = llm.invoke(retry_msgs).content
        out["raw_retry"] = raw2
        try:
            out["parsed"] = parser.parse(unwrap_schema_echo(raw2)).model_dump()
            out["parse_ok"] = True
        except OutputParserException as e2:
            out["error"] = str(e2).splitlines()[0][:300]
    out["raw"] = state.get("raw")
    out["prompt_tokens"] = state.get("prompt_tokens")
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out


def finding_to_text(f: dict) -> str:
    return json.dumps({k: f[k] for k in ("vulnerable", "cwe", "line", "reason")}, indent=2, ensure_ascii=False)
