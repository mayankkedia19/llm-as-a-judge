"""Run the whole pipeline (or part of it). Generator calls always finish before judge calls start.

  python run_all.py --mock               offline end-to-end check (results_mock/)
  python run_all.py --limit 5            pilot on the first 5 test pairs (real models)
  python run_all.py                      full run
  python run_all.py --dspy               full run + DSPy stretch (step 8)
  python run_all.py --from 6             resume from step 6
  python run_all.py --only 7             just recompute metrics
"""
from __future__ import annotations

import argparse
import importlib
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from common import add_common_args, settings_from_args  # noqa: E402
from config import Settings  # noqa: E402

STEPS = {1: "01_load", 2: "02_dedupe", 3: "03_generate", 4: "04_retrieve", 5: "05_perturb",
         6: "06_judge", 7: "07_metrics", 8: "08_dspy_judge"}


def preflight(s: Settings) -> None:
    import requests

    try:
        tags = requests.get(f"{s.ollama_url}/api/tags", timeout=5).json()
    except Exception as e:  # noqa: BLE001
        raise SystemExit(f"Ollama is not reachable at {s.ollama_url} ({e}). Start the Ollama app and retry.")
    have = {m["name"] for m in tags.get("models", [])}
    have |= {n.split(":")[0] for n in have if n.endswith(":latest")}
    missing = [m for m in (s.generator_model, s.judge_model, s.embed_model) if m not in have]
    if missing:
        raise SystemExit("Missing Ollama models: " + ", ".join(missing)
                         + "\nPull them with: " + "; ".join(f"ollama pull {m}" for m in missing))
    print(f"Ollama OK. generator={s.generator_model}  judge={s.judge_model}  embeddings={s.embed_model}")
    print("GPU tip: run `ollama ps` in another terminal to see which model is loaded and that it is on GPU.")


def main() -> None:
    p = add_common_args(argparse.ArgumentParser(description=__doc__,
                                                formatter_class=argparse.RawDescriptionHelpFormatter))
    p.add_argument("--from", dest="start", type=int, default=1, help="start at step K")
    p.add_argument("--only", type=int, default=None, help="run only step K")
    p.add_argument("--dspy", action="store_true", help="also run step 8 (DSPy), then recompute metrics")
    args = p.parse_args()
    s = settings_from_args(args)
    if args.mock and args.dspy:
        print("(--dspy ignored in mock mode)")

    if args.only:
        plan = [args.only]
    else:
        plan = [k for k in range(args.start, 8)]
        if args.dspy and not args.mock:
            plan += [8, 7]
    print(f"Mode: {'MOCK' if s.mock else 'REAL'}  results -> {s.results_dir}  steps {plan}"
          + (f"  limit={s.limit}" if s.limit else ""))
    if not s.mock and any(k >= 2 for k in plan):
        preflight(s)

    for k in plan:
        t0 = time.perf_counter()
        print(f"\n===== step {k}: {STEPS[k]} =====")
        try:
            importlib.import_module(STEPS[k]).main(s)
        except (Exception, KeyboardInterrupt, SystemExit) as e:
            if isinstance(e, SystemExit) and e.code in (0, None):
                continue
            if not isinstance(e, (KeyboardInterrupt, SystemExit)):
                traceback.print_exc()
            else:
                print(e)
            print(f"\nStep {k} failed. Saved work is kept; resume with:\n"
                  f"  python run_all.py --from {k} {_strip_step_flags(sys.argv[1:])}".rstrip())
            sys.exit(1)
        print(f"----- step {k} done in {time.perf_counter() - t0:.1f}s")
    print(f"\nAll done. See {s.path('summary.md')}")


def _strip_step_flags(argv: list[str]) -> str:
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
            continue
        if a in ("--from", "--only"):
            skip = True
            continue
        if a.startswith(("--from=", "--only=")):
            continue
        out.append(a)
    return " ".join(out)


if __name__ == "__main__":
    main()
