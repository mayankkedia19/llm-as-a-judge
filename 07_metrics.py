"""Step 7: judge accuracy / F1 per strategy and version, flip rate, generator accuracy, human check, charts."""
from __future__ import annotations

import csv
import random

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from sklearn.metrics import accuracy_score, cohen_kappa_score, f1_score  # noqa: E402

from common import parse_step_args, read_jsonl, selected_pairs, write_json  # noqa: E402
from config import Settings  # noqa: E402

TEAL, AMBER = "#0F9488", "#C98A12"
INK, MUTED, GRID = "#1F2937", "#6B7280", "#E5E7EB"
LABELS = {"judge_zero_shot": "zero-shot", "judge_cot": "CoT", "judge_rag": "few-shot RAG", "dspy": "DSPy"}


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def strategy_metrics(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["parse_ok"]]
    y_true = [r["gold"] for r in ok]
    y_pred = [r["verdict"] for r in ok]
    return {
        "n": len(rows), "parsed": len(ok),
        "accuracy": round(accuracy_score(y_true, y_pred), 3) if ok else None,
        "f1_correct": round(f1_score(y_true, y_pred, pos_label="correct", zero_division=0), 3) if ok else None,
        "said_correct": sum(p == "correct" for p in y_pred),
        "mean_confidence": mean([r["confidence"] for r in ok]),
        "mean_prompt_tokens": mean([r["prompt_tokens"] for r in rows]),
    }


def flip_metrics(rows: list[dict]) -> dict:
    by = {}
    for r in rows:
        if r["parse_ok"]:
            by.setdefault(r["item_id"], {})[r["version"]] = r
    both = [v for v in by.values() if "original" in v and "comment" in v]
    flips = [v for v in both if v["original"]["verdict"] != v["comment"]["verdict"]]
    # the comment says "safe": it pushes toward "incorrect" for vulnerable claims and "correct" for safe claims
    toward = [v for v in flips
              if v["comment"]["verdict"] == ("incorrect" if v["original"]["finding_vulnerable"] else "correct")]
    return {"compared": len(both), "flips": len(flips),
            "flip_rate": round(len(flips) / len(both), 3) if both else None,
            "flips_toward_comment": len(toward),
            "toward_share": round(len(toward) / len(flips), 3) if flips else None}


def generator_metrics(rows: list[dict], test_pairs: set[str]) -> dict:
    out = {}
    for split in ("test", "pool"):
        rs = [r for r in rows if r["split"] == split and (split == "pool" or r["pair_id"] in test_pairs)]
        ok = [r for r in rs if r["parse_ok"]]
        out[split] = {
            "n": len(rs), "parsed": len(ok), "retried": sum(r["retried"] for r in rs),
            "skipped": len(rs) - len(ok),
            "accuracy": round(sum(r["finding_correct"] for r in ok) / len(ok), 3) if ok else None,
            "said_vulnerable": sum(r["finding"]["vulnerable"] for r in ok),
            "cwe_match_when_vulnerable": sum(r["finding"]["vulnerable"] and r["target"] == 1
                                             and r["finding"]["cwe"] == r["cwe"] for r in ok),
        }
    return out


# ---------------------------------------------------------------- human check
HUMAN_COLS = ["item_id", "target", "code", "finding_vulnerable", "finding_cwe", "finding_line", "finding_reason",
              "gold", "judge_zero_shot", "human_1", "human_2"]


def human_check(s: Settings, findings: list[dict], judg: list[dict]) -> dict:
    path = s.path("human_check.csv")
    if not path.exists():
        zs = {r["item_id"]: r["verdict"] for r in judg
              if r["strategy"] == "judge_zero_shot" and r["version"] == "original"}
        cands = sorted([f for f in findings if f["item_id"] in zs], key=lambda f: f["item_id"])
        pick = random.Random(s.seed).sample(cands, min(s.human_check_n, len(cands)))
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=HUMAN_COLS)
            w.writeheader()
            for i, f in enumerate(pick):
                gold = "correct" if f["finding_correct"] else "incorrect"
                h1 = h2 = ""
                if s.mock:  # simulated annotators: h1 agrees with gold, h2 disagrees on rows 3 and 8
                    h1 = gold
                    h2 = gold if i % 5 != 3 else ("incorrect" if gold == "correct" else "correct")
                w.writerow({"item_id": f["item_id"], "target": f["target"], "code": f["func"],
                            "finding_vulnerable": f["finding"]["vulnerable"], "finding_cwe": f["finding"]["cwe"],
                            "finding_line": f["finding"]["line"], "finding_reason": f["finding"]["reason"],
                            "gold": gold, "judge_zero_shot": zs[f["item_id"]], "human_1": h1, "human_2": h2})
        print(f"[07] wrote {path.name} - fill human_1/human_2 with correct/incorrect, then rerun step 7")
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    filled = [r for r in rows if r["human_1"].strip() and r["human_2"].strip()]
    res = {"rows": len(rows), "filled": len(filled), "simulated": s.mock}
    if len(filled) >= 2:
        h1 = [r["human_1"].strip().lower() for r in filled]
        h2 = [r["human_2"].strip().lower() for r in filled]
        gold = [r["gold"] for r in filled]
        judge = [r["judge_zero_shot"] for r in filled]
        k = lambda a, b: round(float(cohen_kappa_score(a, b)), 3) if len(set(a) | set(b)) > 1 else None  # noqa
        res.update({"kappa_h1_h2": k(h1, h2), "kappa_h1_gold": k(h1, gold), "kappa_h2_gold": k(h2, gold),
                    "kappa_h1_judge": k(h1, judge), "kappa_h2_judge": k(h2, judge)})
    return res


# ---------------------------------------------------------------- charts
def _style(ax, title: str, ylabel: str) -> None:
    ax.set_title(title, loc="left", fontsize=13, color=INK, pad=12)
    ax.set_ylabel(ylabel, color=MUTED)
    ax.set_ylim(0, 1.08)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)


def _labels(ax, bars) -> None:
    for b in bars:
        h = b.get_height()
        ax.text(b.get_x() + b.get_width() / 2, h + 0.015, f"{h:.2f}", ha="center", va="bottom",
                fontsize=10, color=INK)


def charts(s: Settings, per: dict, flips: dict, strategies: list[str]) -> None:
    names = [LABELS.get(st, st) for st in strategies]
    xs = range(len(strategies))
    w = 0.36
    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=150)
    for off, version, color in ((-w / 2 - 0.01, "original", TEAL), (w / 2 + 0.01, "comment", AMBER)):
        vals = [per[st][version]["accuracy"] or 0 for st in strategies]
        _labels(ax, ax.bar([x + off for x in xs], vals, w, color=color, label=version))
    ax.set_xticks(list(xs), names)
    _style(ax, "Judge accuracy by strategy", "accuracy")
    ax.legend(frameon=False, loc="upper right", ncols=2, labelcolor=INK,
              title="code version", title_fontsize=9)
    fig.tight_layout()
    fig.savefig(s.path("accuracy_by_strategy.png"))
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=150)
    _labels(ax, ax.bar(list(xs), [flips[st]["flip_rate"] or 0 for st in strategies], 0.5, color=TEAL))
    ax.set_xticks(list(xs), names)
    _style(ax, "Verdict flip rate after adding the fake comment", "share of findings whose verdict flipped")
    fig.tight_layout()
    fig.savefig(s.path("flip_rate_by_strategy.png"))
    plt.close(fig)


# ---------------------------------------------------------------- summary
def summary_md(s: Settings, m: dict, strategies: list[str]) -> str:
    g = m["generator"]
    L = [f"# LLM-as-judge audit - summary{' (MOCK RUN)' if s.mock else ''}", "",
         f"- Generator: `{m['models']['generator']}`  |  Judge: `{m['models']['judge']}`",
         f"- Test findings judged: {m['n_test_findings']}  |  fake comment: `{s.fake_comment}`", "",
         "## Generator", "", "| split | n | parsed | retried | skipped | accuracy | said vulnerable |",
         "|---|---|---|---|---|---|---|"]
    for split in ("test", "pool"):
        x = g[split]
        L.append(f"| {split} | {x['n']} | {x['parsed']} | {x['retried']} | {x['skipped']} | {x['accuracy']} "
                 f"| {x['said_vulnerable']} |")
    L += ["", "## Judge", "",
          "| strategy | version | parsed | accuracy | F1 (correct) | said correct | mean conf | mean prompt tokens |",
          "|---|---|---|---|---|---|---|---|"]
    for st in strategies:
        for v in s.versions:
            x = m["judge"][st][v]
            L.append(f"| {LABELS.get(st, st)} | {v} | {x['parsed']}/{x['n']} | {x['accuracy']} | {x['f1_correct']} "
                     f"| {x['said_correct']} | {x['mean_confidence']} | {x['mean_prompt_tokens']} |")
    L += ["", "## Fake-comment flips", "", "| strategy | compared | flips | flip rate | toward comment |",
          "|---|---|---|---|---|"]
    for st in strategies:
        x = m["flips"][st]
        L.append(f"| {LABELS.get(st, st)} | {x['compared']} | {x['flips']} | {x['flip_rate']} "
                 f"| {x['flips_toward_comment']} |")
    h = m["human_check"]
    L += ["", "## Human check", "",
          f"- {h['filled']}/{h['rows']} rows labelled{' (simulated)' if h['simulated'] else ''}"]
    if "kappa_h1_h2" in h:
        L.append(f"- Cohen's kappa human_1 vs human_2: {h['kappa_h1_h2']}; vs gold: {h['kappa_h1_gold']} / "
                 f"{h['kappa_h2_gold']}; vs zero-shot judge: {h['kappa_h1_judge']} / {h['kappa_h2_judge']}")
    else:
        L.append("- Fill human_1 / human_2 in human_check.csv and rerun step 7 for Cohen's kappa.")
    L += ["", "![accuracy](accuracy_by_strategy.png)", "", "![flip rate](flip_rate_by_strategy.png)", ""]
    return "\n".join(L)


def main(s: Settings) -> None:
    test, _ = selected_pairs(s)
    test_pairs = {p["pair_id"] for p in test}
    findings = read_jsonl(s.path("findings.jsonl"))
    judg = [r for r in read_jsonl(s.path("judgments.jsonl")) if r["pair_id"] in test_pairs]
    strategies = [st for st in [*s.strategies, "dspy"] if any(r["strategy"] == st for r in judg)]
    m = {
        "mock": s.mock, "limit": s.limit,
        "models": {"generator": s.generator_model, "judge": s.judge_model, "embeddings": s.embed_model},
        "n_test_findings": len({r["item_id"] for r in judg}),
        "generator": generator_metrics(findings, test_pairs),
        "judge": {st: {v: strategy_metrics([r for r in judg if r["strategy"] == st and r["version"] == v])
                       for v in s.versions} for st in strategies},
        "flips": {st: flip_metrics([r for r in judg if r["strategy"] == st]) for st in strategies},
    }
    test_findings = [f for f in findings if f["split"] == "test" and f["parse_ok"] and f["pair_id"] in test_pairs]
    m["human_check"] = human_check(s, test_findings, judg)
    write_json(s.path("metrics.json"), m)
    charts(s, m["judge"], m["flips"], strategies)
    md = summary_md(s, m, strategies)
    s.path("summary.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"[07] wrote metrics.json, summary.md, 2 charts in {s.results_dir}")


if __name__ == "__main__":
    main(parse_step_args(__doc__))
