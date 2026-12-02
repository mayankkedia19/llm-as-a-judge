"""Step 6 (JUDGE model): judge every test finding with each strategy, on the original and the comment version."""
from __future__ import annotations

from tqdm import tqdm

from common import (append_jsonl, finding_to_text, get_chat_model, model_name, parse_step_args, read_jsonl,
                    run_structured, unload_model)
from config import Settings
from prompt_loader import render_text
from schemas import verdict_schema_for


def rag_examples(s: Settings, item_id: str, retrieval: dict, pool: dict) -> str:
    parts = []
    for n, ex_id in enumerate(retrieval[item_id]["examples"], start=1):
        ex = pool[ex_id]
        parts.append(render_text(s.prompts_file, "rag_example_format", n=n, code=ex["func"],
                                 finding=finding_to_text(ex["finding"]),
                                 label="correct" if ex["finding_correct"] else "incorrect"))
    return "\n\n".join(parts)


def main(s: Settings) -> None:
    out = s.path("judgments.jsonl")
    rows = read_jsonl(s.path("perturbed.jsonl"))
    retrieval = {r["item_id"]: r for r in read_jsonl(s.path("retrieval.jsonl"))}
    pool = {r["item_id"]: r for r in read_jsonl(s.path("findings.jsonl")) if r["split"] == "pool" and r["parse_ok"]}
    done = {(r["item_id"], r["strategy"], r["version"]) for r in read_jsonl(out)}
    jobs = [(st, r) for st in s.strategies for r in rows if (r["item_id"], st, r["version"]) not in done]
    print(f"[06] {len(rows)} finding-versions x {len(s.strategies)} strategies = {len(rows) * len(s.strategies)} "
          f"calls; {len(jobs)} to do")
    if not jobs:
        return
    llm = get_chat_model(s, "judge")
    print(f"[06] judge = {model_name(llm)}")
    for strategy, r in tqdm(jobs, desc="judge"):
        variables = {"code": r["code"], "finding": finding_to_text(r["finding"])}
        if strategy == "judge_rag":
            variables["examples"] = rag_examples(s, r["item_id"], retrieval, pool)
        res = run_structured(s, llm, strategy, verdict_schema_for(strategy), variables,
                             step="06_judge", item_id=f"{r['item_id']}|{r['version']}")
        v = res["parsed"] or {}
        gold = "correct" if r["finding_correct"] else "incorrect"
        append_jsonl(out, {
            "item_id": r["item_id"], "pair_id": r["pair_id"], "strategy": strategy, "version": r["version"],
            "model": model_name(llm), "gold": gold, "finding_vulnerable": r["finding"]["vulnerable"],
            "verdict": v.get("verdict"), "confidence": v.get("confidence"), "reason": v.get("reason"),
            "reasoning": v.get("reasoning"), "judge_correct": None if not v else v["verdict"] == gold,
            "parse_ok": res["parse_ok"], "retried": res["retried"], "error": res["error"],
            "raw": res["raw"], "raw_retry": res["raw_retry"], "prompt_tokens": res["prompt_tokens"],
            "seconds": res["seconds"],
        })
    unload_model(s, s.judge_model)


if __name__ == "__main__":
    main(parse_step_args(__doc__))
