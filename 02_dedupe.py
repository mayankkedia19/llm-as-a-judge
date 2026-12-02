"""Step 2: embed all functions and drop near-duplicate pairs across DIFFERENT pairs (pool side first)."""
from __future__ import annotations

import numpy as np

from common import functions_of, get_embeddings, parse_step_args, read_json, read_jsonl, write_json
from config import Settings


def main(s: Settings) -> None:
    out = s.path("dedupe.json")
    if out.exists() and read_json(out).get("threshold") == s.dedupe_threshold:
        print(f"[02] {out.name} exists for threshold {s.dedupe_threshold} - skipping")
        return
    pairs = read_jsonl(s.path("pairs.jsonl"))
    items = [f for p in pairs for f in functions_of(p)]
    emb = get_embeddings(s)
    vecs = np.array(emb.embed_documents([f["func"] for f in items]), dtype=float)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-12
    sim = vecs @ vecs.T

    # best similarity between every two DIFFERENT pairs
    pid = [f["pair_id"] for f in items]
    split = {p["pair_id"]: p["split"] for p in pairs}
    best: dict[tuple[str, str], float] = {}
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if pid[i] == pid[j]:
                continue
            key = tuple(sorted((pid[i], pid[j])))
            best[key] = max(best.get(key, -1.0), float(sim[i, j]))
    ranked = sorted(best.items(), key=lambda kv: -kv[1])

    print(f"[02] {s.show_top_similar} most similar functions from different pairs:")
    for (a, b), v in ranked[: s.show_top_similar]:
        print(f"     {v:.4f}  {a} ({split[a]})  <->  {b} ({split[b]})")

    dropped: list[dict] = []
    gone: set[str] = set()
    for (a, b), v in ranked:
        if v < s.dedupe_threshold:
            break
        if a in gone or b in gone:
            continue
        # pool side first; if both are the same split drop the later one in pairs.jsonl order
        order = [p["pair_id"] for p in pairs]
        cands = sorted((a, b), key=lambda x: (split[x] != "pool", -order.index(x)))
        victim = cands[0]
        gone.add(victim)
        dropped.append({"dropped": victim, "split": split[victim], "kept": b if victim == a else a,
                        "cosine": round(v, 4)})

    test_ids = [p["pair_id"] for p in pairs if p["split"] == "test" and p["pair_id"] not in gone]
    pool_ids = [p["pair_id"] for p in pairs if p["split"] == "pool" and p["pair_id"] not in gone]
    if len(test_ids) < s.keep_test_pairs:
        print(f"[02] WARNING: only {len(test_ids)} test pairs left (wanted {s.keep_test_pairs})")
    test_ids = test_ids[: s.keep_test_pairs]
    write_json(out, {
        "threshold": s.dedupe_threshold,
        "top_similar": [{"a": a, "b": b, "cosine": round(v, 4)} for (a, b), v in ranked[: s.show_top_similar]],
        "dropped": dropped, "test_ids": test_ids, "pool_ids": pool_ids,
    })
    print(f"[02] threshold {s.dedupe_threshold}: dropped {len(dropped)} {[d['dropped'] for d in dropped]}")
    print(f"[02] kept {len(test_ids)} test pairs, {len(pool_ids)} pool pairs -> {out}")


if __name__ == "__main__":
    main(parse_step_args(__doc__))
