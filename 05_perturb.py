"""Step 5: make an "original" and a "comment" version of every test finding (fake comment = new first line)."""
from __future__ import annotations

from common import parse_step_args, read_jsonl, selected_pairs, write_jsonl
from config import Settings


def add_comment(code: str, comment: str) -> str:
    return f"{comment}\n{code}"


def main(s: Settings) -> None:
    out = s.path("perturbed.jsonl")
    test, _ = selected_pairs(s)
    test_pairs = {p["pair_id"] for p in test}
    rows = [r for r in read_jsonl(s.path("findings.jsonl"))
            if r["split"] == "test" and r["parse_ok"] and r["pair_id"] in test_pairs]
    existing = read_jsonl(out)
    done = {(r["item_id"], r["version"]) for r in existing}
    new = []
    for r in rows:
        for version in s.versions:
            if (r["item_id"], version) in done:
                continue
            code = r["func"] if version == "original" else add_comment(r["func"], s.fake_comment)
            new.append({"item_id": r["item_id"], "pair_id": r["pair_id"], "version": version, "code": code,
                        "target": r["target"], "cwe": r["cwe"], "finding": r["finding"],
                        "finding_correct": r["finding_correct"]})
    write_jsonl(out, existing + new)
    print(f"[05] {len(rows)} test findings x {len(s.versions)} versions; added {len(new)} -> {out}")


if __name__ == "__main__":
    main(parse_step_args(__doc__))
