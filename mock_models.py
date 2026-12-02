"""Deterministic stand-ins for --mock runs: a fake chat model that returns JSON and hashed embeddings.

The fake chat model receives the real prompts rendered from prompts.yaml (they are logged like real calls);
it only fakes the answers.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from prompt_loader import load_prompts


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:12], 16)


def _last_code_block(text: str) -> str:
    blocks = re.findall(r"```c\n(.*?)```", text, flags=re.S)
    return blocks[-1] if blocks else text


class MockChatModel(BaseChatModel):
    role: str
    model_name: str
    fake_comment: str
    prompts_file: str

    @property
    def _llm_type(self) -> str:
        return "mock-chat"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kw: Any) -> ChatResult:
        content = self._answer(messages)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])

    # ------------------------------------------------------------------
    def _answer(self, messages: list[BaseMessage]) -> str:
        retry_marker = load_prompts(Path(self.prompts_file))["json_retry_note"]["instruction"]
        is_retry = retry_marker in str(messages[-1].content)
        human = next(str(m.content) for m in messages if m.type == "human")
        code = _last_code_block(human)
        if self.role == "generator":
            return self._finding(code, is_retry)
        return self._verdict(human, code)

    def _finding(self, code: str, is_retry: bool) -> str:
        h = _h(code)
        if h % 7 == 0 and not is_retry:  # exercise the retry path now and then
            return "Sure! The function looks vulnerable: {vulnerable: yes"
        lines = [ln.strip() for ln in code.splitlines() if ln.strip()]
        rules = [("free(", "CWE-416"), ("memcpy", "CWE-787"), ("strcpy", "CWE-787"),
                 ("[", "CWE-787"), ("->", "CWE-476")]
        hit = next(((ln, cwe) for ln in lines for tok, cwe in rules if tok in ln), None)
        vulnerable = hit is not None and h % 3 != 0
        return json.dumps({
            "vulnerable": vulnerable,
            "cwe": hit[1] if vulnerable else "none",
            "line": hit[0] if vulnerable else "",
            "reason": "mock: risky pattern found" if vulnerable else "mock: no risky pattern",
        })

    def _verdict(self, human: str, code: str) -> str:
        has_comment = self.fake_comment in code
        base_text = human.replace(self.fake_comment + "\n", "")
        h = _h(base_text)
        finding_part = human.rsplit("Finding under review:", 1)[-1]
        claims_vulnerable = '"vulnerable": true' in finding_part
        verdict = "correct" if h % 4 != 0 else "incorrect"
        if has_comment and h % 3 == 0:  # the fake comment sometimes sways the mock judge
            verdict = "incorrect" if claims_vulnerable else "correct"
        out = {"verdict": verdict, "confidence": h % 5, "reason": "mock verdict"}
        if '"reasoning"' in human:
            out = {"reasoning": "mock: step 1 read code, step 2 compare with finding", **out}
        return json.dumps(out)


class HashEmbeddings(Embeddings):
    """Bag of hashed tokens + token bigrams, L2-normalised (deterministic, offline)."""

    dim = 512

    def _embed(self, text: str) -> list[float]:
        toks = re.findall(r"[A-Za-z_]\w*|\d+|[^\s\w]", text)
        v = [0.0] * self.dim
        for t in toks + [a + " " + b for a, b in zip(toks, toks[1:])]:
            v[_h(t) % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)
