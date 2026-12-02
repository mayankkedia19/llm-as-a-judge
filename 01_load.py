"""Step 1: load PrimeVul paired rows as LangChain Documents, build balanced vulnerable/fixed pairs."""
from __future__ import annotations

import random
import re
from collections import defaultdict
from typing import Iterator

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document

from common import parse_step_args, read_jsonl, write_jsonl
from config import Settings


class PrimeVulLoader(BaseLoader):
    """Document loader: one Document per JSONL row (page_content = function, metadata = the rest)."""

    def __init__(self, path):
        self.path = path

    def lazy_load(self) -> Iterator[Document]:
        for i, row in enumerate(read_jsonl(self.path)):
            cwe = row.get("cwe") or []
            meta = {
                "row": i,
                "commit_id": row["commit_id"],
                "target": int(row["target"]),
                "cwe": cwe if isinstance(cwe, list) else [cwe],
                "project": row.get("project", ""),
            }
            yield Document(page_content=row["func"], metadata=meta)


def func_name(code: str) -> str:
    m = re.search(r"(\w+)\s*\(", code.split("{", 1)[0])
    return m.group(1) if m else ""


def n_lines(code: str) -> int:
    return sum(1 for ln in code.splitlines() if ln.strip())


def build_pairs(docs: list[Document], s: Settings) -> dict[str, list[dict]]:
    by_commit: dict[str, list[Document]] = defaultdict(list)
    for d in docs:
        by_commit[d.metadata["commit_id"]].append(d)

    by_cwe: dict[str, list[dict]] = defaultdict(list)
    for commit in sorted(by_commit):
        by_name: dict[str, dict[int, Document]] = defaultdict(dict)
        for d in by_commit[commit]:
            by_name[func_name(d.page_content)].setdefault(d.metadata["target"], d)
        for name in sorted(by_name):  # one pair per commit: first valid function name
            pair = by_name[name]
            if 1 not in pair or 0 not in pair:
                continue
            vul, fix = pair[1], pair[0]
            cwe = next((c for c in vul.metadata["cwe"] if c in s.cwes), None)
            if cwe is None:
                continue
            if max(n_lines(vul.page_content), n_lines(fix.page_content)) > s.max_lines:
                continue
            if vul.page_content.strip() == fix.page_content.strip():
                continue
            by_cwe[cwe].append({
                "pair_id": commit[:12], "commit_id": commit, "cwe": cwe,
                "project": vul.metadata["project"], "func_name": name,
                "vul_func": vul.page_content, "fix_func": fix.page_content,
            })
            break
    return by_cwe


def round_robin(by_cwe: dict[str, list[dict]], s: Settings) -> list[dict]:
    rng = random.Random(s.seed)
    queues = {c: rng.sample(by_cwe.get(c, []), len(by_cwe.get(c, []))) for c in s.cwes}
    out: list[dict] = []
    while any(queues.values()):
        for c in s.cwes:
            if queues[c]:
                out.append(queues[c].pop(0))
    return out


def main(s: Settings) -> None:
    out = s.path("pairs.jsonl")
    if out.exists():
        print(f"[01] {out.name} exists - skipping (delete it to rebuild)")
        return
    if not s.data_file.exists():
        if s.mock:
            from mock_data import write_mock_data

            write_mock_data(s.data_file)
        else:
            raise SystemExit(f"Missing {s.data_file}. Download primevul_test_paired.jsonl (see README).")

    docs = PrimeVulLoader(s.data_file).load()
    by_cwe = build_pairs(docs, s)
    print(f"[01] {len(docs)} documents; eligible pairs per CWE: "
          + ", ".join(f"{c}={len(by_cwe.get(c, []))}" for c in s.cwes))
    ordered = round_robin(by_cwe, s)
    need = s.n_test_pairs + s.n_pool_pairs
    if len(ordered) < need:
        raise SystemExit(f"only {len(ordered)} eligible pairs, need {need}")
    rows = [{**p, "split": "test" if i < s.n_test_pairs else "pool"} for i, p in enumerate(ordered[:need])]
    write_jsonl(out, rows)
    for split in ("test", "pool"):
        cw = [r["cwe"] for r in rows if r["split"] == split]
        print(f"[01] {split}: {len(cw)} pairs  " + ", ".join(f"{c}={cw.count(c)}" for c in s.cwes))
    print(f"[01] wrote {out}")


if __name__ == "__main__":
    main(parse_step_args(__doc__))
