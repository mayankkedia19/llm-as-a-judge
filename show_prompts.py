"""Print every prompt in prompts/prompts.yaml with its anatomy parts labelled (for the live demo)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from config import Settings  # noqa: E402
from prompt_loader import ANATOMY, build_chat_prompt, load_prompts  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

LABEL = {"role": "ROLE (system message)", "instruction": "INSTRUCTION", "context": "CONTEXT",
         "input_template": "INPUT TEMPLATE", "output_indicator": "OUTPUT INDICATOR"}


def main() -> None:
    path = Settings().prompts_file
    prompts = load_prompts(path)
    print(f"{len(prompts)} prompts in {path.relative_to(ROOT)}\n")
    for pid, e in prompts.items():
        users = e["used_by"] if isinstance(e["used_by"], list) else [e["used_by"]]
        print("=" * 78)
        print(f"{pid}   used_by: {', '.join(users)}   technique: {e['technique']}")
        print("=" * 78)
        for part in ANATOMY:
            if e[part]:
                print(f"--- {LABEL[part]} ---")
                print(e[part])
        if pid.startswith(("generator", "judge_")):
            vars_ = sorted(set(build_chat_prompt(path, pid).input_variables))
            print(f"--- variables filled at run time: {', '.join(vars_)}")
        print()


if __name__ == "__main__":
    main()
