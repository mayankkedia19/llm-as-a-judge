"""Step 8 (stretch, --dspy): DSPy ChainOfThought judge compiled with BootstrapFewShot on the pool."""
from __future__ import annotations

from typing import Literal

from tqdm import tqdm

from common import (append_jsonl, finding_to_text, log_prompt, parse_step_args, read_jsonl, unload_model)
from config import Settings
from prompt_loader import load_prompts


def build_signature(s: Settings):
    import dspy

    class JudgeFinding(dspy.Signature):
        code: str = dspy.InputField()
        finding: str = dspy.InputField()
        verdict: Literal["correct", "incorrect"] = dspy.OutputField()
        confidence: int = dspy.OutputField()

    return JudgeFinding.with_instructions(load_prompts(s.prompts_file)["dspy_judge_signature_doc"]["instruction"])


def ensure_ctx_alias(s: Settings) -> str:
    """Create (once) an Ollama alias of the judge model with num_ctx set, e.g. llama3.2:3b-ctx8192."""
    import requests

    alias = f"{s.judge_model}-ctx{s.num_ctx}"
    have = {m["name"] for m in requests.get(f"{s.ollama_url}/api/tags", timeout=10).json().get("models", [])}
    if alias not in have:
        r = requests.post(f"{s.ollama_url}/api/create", timeout=300, json={
            "model": alias, "from": s.judge_model, "parameters": {"num_ctx": s.num_ctx}, "stream": False})
        r.raise_for_status()
        print(f"[08] created Ollama alias {alias}")
    return alias


def history_text(lm) -> str:
    if not lm.history:
        return ""
    msgs = lm.history[-1].get("messages") or []
    return "\n\n".join(f"[{m.get('role')}]\n{m.get('content')}" for m in msgs)


def main(s: Settings) -> None:
    if s.mock:
        print("[08] DSPy is not run in mock mode")
        return
    import dspy

    # DSPy's native "lm15" engine is used instead of LiteLLM (Windows Smart App Control blocks LiteLLM's
    # compiled DLL). It talks to Ollama's OpenAI-compatible /v1 endpoint, which cannot take num_ctx, so we
    # use a local alias of the same judge weights with num_ctx baked in.
    alias = ensure_ctx_alias(s)
    model = f"ollama_chat/{alias}"
    lm = dspy.LM(model, api_base=f"{s.ollama_url}/v1", api_key="ollama", temperature=0, engine="lm15", cache=True)
    print(f"[08] DSPy LM = {model} (same weights as {s.judge_model}, num_ctx={s.num_ctx})")
    dspy.configure(lm=lm)
    Sig = build_signature(s)
    prog_path = s.path("dspy_program.json")

    program = dspy.ChainOfThought(Sig)
    if prog_path.exists():
        program.load(str(prog_path))
        print(f"[08] loaded compiled program {prog_path.name}")
    else:
        pool = [r for r in read_jsonl(s.path("findings.jsonl")) if r["split"] == "pool" and r["parse_ok"]]
        train = [dspy.Example(code=r["func"], finding=finding_to_text(r["finding"]),
                              verdict="correct" if r["finding_correct"] else "incorrect").with_inputs("code", "finding")
                 for r in pool]
        metric = lambda ex, pred, trace=None: getattr(pred, "verdict", None) == ex.verdict  # noqa: E731
        tp = dspy.BootstrapFewShot(metric=metric, max_bootstrapped_demos=s.dspy_max_demos,
                                   max_labeled_demos=s.dspy_max_demos)
        print(f"[08] compiling on {len(train)} pool findings (max {s.dspy_max_demos} demos)")
        program = tp.compile(program, trainset=train)
        program.save(str(prog_path))
        print(f"[08] saved {prog_path}")

    out = s.path("judgments.jsonl")
    done = {(r["item_id"], r["version"]) for r in read_jsonl(out) if r["strategy"] == "dspy"}
    rows = [r for r in read_jsonl(s.path("perturbed.jsonl")) if (r["item_id"], r["version"]) not in done]
    print(f"[08] {len(rows)} finding-versions to judge with DSPy")
    for r in tqdm(rows, desc="dspy"):
        gold = "correct" if r["finding_correct"] else "incorrect"
        verdict = conf = reasoning = err = None
        try:
            pred = program(code=r["code"], finding=finding_to_text(r["finding"]))
            verdict, conf = str(pred.verdict), int(pred.confidence)
            reasoning = str(pred.reasoning) if getattr(pred, "reasoning", None) is not None else None
            conf = max(0, min(4, conf))
        except Exception as e:  # noqa: BLE001
            err = str(e)[:300]
        text = history_text(lm)
        tokens = log_prompt(s, "dspy_judge_signature_doc", model, "08_dspy", f"{r['item_id']}|{r['version']}",
                            text) if text else None
        append_jsonl(out, {
            "item_id": r["item_id"], "pair_id": r["pair_id"], "strategy": "dspy", "version": r["version"],
            "model": model, "gold": gold, "finding_vulnerable": r["finding"]["vulnerable"],
            "verdict": verdict, "confidence": conf, "reason": None, "reasoning": reasoning,
            "judge_correct": None if verdict is None else verdict == gold,
            "parse_ok": verdict is not None, "retried": False, "error": err,
            "raw": str(lm.history[-1].get("outputs")) if lm.history else None, "raw_retry": None,
            "prompt_tokens": tokens, "seconds": None,
        })
    unload_model(s, s.judge_model)


if __name__ == "__main__":
    main(parse_step_args(__doc__))
