"""Step 4: FAISS index over POOL findings; pick RAG examples for each test finding."""
from __future__ import annotations

from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document

from common import finding_to_text, get_embeddings, parse_step_args, read_jsonl, selected_pairs, write_jsonl
from config import Settings


def doc_text(row: dict) -> str:
    return f"{row['func']}\n\n{finding_to_text(row['finding'])}"


def main(s: Settings) -> None:
    out = s.path("retrieval.jsonl")
    test, _ = selected_pairs(s)
    test_pairs = {p["pair_id"] for p in test}
    rows = [r for r in read_jsonl(s.path("findings.jsonl")) if r["parse_ok"]]
    pool = [r for r in rows if r["split"] == "pool"]
    queries = [r for r in rows if r["split"] == "test" and r["pair_id"] in test_pairs]
    done = {r["item_id"] for r in read_jsonl(out)}
    todo = [q for q in queries if q["item_id"] not in done]
    print(f"[04] {len(pool)} pool findings in the bank, {len(queries)} test findings, {len(todo)} to retrieve")
    if not todo:
        return
    assert not {r["pair_id"] for r in pool} & test_pairs, "pool overlaps test"

    docs = [Document(page_content=doc_text(r),
                     metadata={"item_id": r["item_id"], "label": "correct" if r["finding_correct"] else "incorrect"})
            for r in pool]
    store = FAISS.from_documents(docs, get_embeddings(s))
    results = []
    for q in todo:
        hits = store.similarity_search_with_score(doc_text(q), k=len(docs))  # L2 distance, nearest first
        chosen = hits[: s.rag_k]
        rest = hits[s.rag_k:]
        labels = {d.metadata["label"] for d, _ in chosen}
        extra = None
        if len(labels) == 1:
            extra = next(((d, sc) for d, sc in rest if d.metadata["label"] not in labels), None)
        if extra is None and rest:
            extra = rest[0]
        if extra is not None:
            chosen.append(extra)
        results.append({
            "item_id": q["item_id"],
            "examples": [d.metadata["item_id"] for d, _ in chosen],
            "labels": [d.metadata["label"] for d, _ in chosen],
            "distances": [round(float(sc), 4) for _, sc in chosen],
        })
    write_jsonl(out, read_jsonl(out) + results)
    print(f"[04] wrote {len(results)} retrievals -> {out}")


if __name__ == "__main__":
    main(parse_step_args(__doc__))
