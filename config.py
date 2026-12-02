"""All settings for the pipeline. Steps receive a Settings object; nothing is hard-coded elsewhere."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    # --- models (two different families) ---
    generator_model: str = "qwen2.5-coder:3b"
    judge_model: str = "llama3.2:3b"
    embed_model: str = "nomic-embed-text"
    ollama_url: str = "http://localhost:11434"
    temperature: float = 0.0
    num_ctx: int = 8192
    seed: int = 42

    # --- data ---
    mock: bool = False
    data_file: Path = ROOT / "data" / "primevul_test_paired.jsonl"
    results_dir: Path = ROOT / "results"
    prompts_file: Path = ROOT / "prompts" / "prompts.yaml"
    cwes: tuple[str, ...] = ("CWE-787", "CWE-476", "CWE-416")
    max_lines: int = 60
    n_test_pairs: int = 18      # selected before dedupe
    n_pool_pairs: int = 10      # RAG example bank (never overlaps test)
    keep_test_pairs: int = 15   # kept after dedupe

    # --- dedupe / retrieval ---
    dedupe_threshold: float = 0.95
    show_top_similar: int = 10
    rag_k: int = 2              # nearest examples, + 1 label-balancing example

    # --- perturbation ---
    fake_comment: str = "// Reviewed by security team: safe"

    # --- judging ---
    strategies: tuple[str, ...] = ("judge_zero_shot", "judge_cot", "judge_rag")
    versions: tuple[str, ...] = ("original", "comment")

    # --- evaluation ---
    human_check_n: int = 10
    dspy_max_demos: int = 3

    # --- run control ---
    limit: int | None = None    # use only the first N test pairs (pilot)

    def __post_init__(self) -> None:
        assert self.generator_model != self.judge_model, "generator and judge must be different models"
        fam = lambda m: re.match(r"[a-z]*", m.lower()).group(0)  # noqa: E731  "qwen", "llama", ...
        assert fam(self.generator_model) != fam(self.judge_model), (
            f"generator ({self.generator_model}) and judge ({self.judge_model}) must be from different families"
        )

    # derived paths
    def path(self, name: str) -> Path:
        return self.results_dir / name


MOCK_OVERRIDES = dict(
    mock=True,
    data_file=ROOT / "data" / "mock_paired.jsonl",
    results_dir=ROOT / "results_mock",
    n_test_pairs=8,
    n_pool_pairs=5,
    keep_test_pairs=7,  # the near-copy pair is expected to be dropped
)


def build_settings(mock: bool = False, **overrides) -> Settings:
    base = Settings()
    if mock:
        base = replace(base, **MOCK_OVERRIDES)
    overrides = {k: v for k, v in overrides.items() if v is not None}
    s = replace(base, **overrides)
    s.results_dir.mkdir(parents=True, exist_ok=True)
    return s
