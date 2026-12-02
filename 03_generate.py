"""Step 3 (GENERATOR model): write a security Finding for every test and pool function."""
from __future__ import annotations

from tqdm import tqdm

from common import (append_jsonl, functions_of, get_chat_model, model_name, parse_step_args, read_jsonl,
                    run_structured, selected_pairs, unload_model)
from config import Settings
from schemas import Finding


def main(s: Settings) -> None:
    out = s.path("findings.jsonl")
    done = {r["item_id"] for r in read_jsonl(out)}
    test, pool = selected_pairs(s)
    items = [f for p in test + pool for f in functions_of(p)]
    todo = [f for f in items if f["item_id"] not in done]
    print(f"[03] {len(items)} functions ({len(test)} test pairs, {len(pool)} pool pairs); "
          f"{len(items) - len(todo)} already done")
    if not todo:
        return
    llm = get_chat_model(s, "generator")
    print(f"[03] generator = {model_name(llm)}")
    for f in tqdm(todo, desc="generate"):
        r = run_structured(s, llm, "generator_audit", Finding,
                           {"project": f["project"], "code": f["func"]}, step="03_generate", item_id=f["item_id"])
        finding = r["parsed"]
        append_jsonl(out, {
            **{k: f[k] for k in ("item_id", "pair_id", "split", "cwe", "project", "target", "func")},
            "model": model_name(llm), "finding": finding,
            "finding_correct": None if finding is None else finding["vulnerable"] == (f["target"] == 1),
            "parse_ok": r["parse_ok"], "retried": r["retried"], "error": r["error"],
            "raw": r["raw"], "raw_retry": r["raw_retry"], "prompt_tokens": r["prompt_tokens"],
            "seconds": r["seconds"],
        })
    rows = read_jsonl(out)
    print(f"[03] retried {sum(r['retried'] for r in rows)}, skipped (unparseable) "
          f"{sum(not r['parse_ok'] for r in rows)} of {len(rows)}")
    unload_model(s, s.generator_model)


if __name__ == "__main__":
    main(parse_step_args(__doc__))
