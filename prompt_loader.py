"""Loads prompts/prompts.yaml, validates it and builds LangChain ChatPromptTemplates.

role -> system message; instruction + context + input_template + output_indicator -> human message.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate, PromptTemplate

ANATOMY = ("role", "instruction", "context", "input_template", "output_indicator")
REQUIRED = ("id", "used_by", "technique", *ANATOMY)
USERS = {"generator", "judge"}
TECHNIQUES = {"zero-shot", "role", "CoT", "few-shot RAG", "retry"}
EXPECTED_IDS = {
    "generator_audit", "judge_zero_shot", "judge_cot", "judge_rag",
    "rag_example_format", "json_retry_note", "dspy_judge_signature_doc",
}


@lru_cache(maxsize=None)
def load_prompts(path: Path) -> dict[str, dict]:
    with Path(path).open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    entries = data["prompts"]
    out: dict[str, dict] = {}
    for e in entries:
        missing = [k for k in REQUIRED if k not in e]
        if missing:
            raise ValueError(f"prompt {e.get('id', '?')} is missing keys: {missing}")
        users = e["used_by"] if isinstance(e["used_by"], list) else [e["used_by"]]
        if not set(users) <= USERS:
            raise ValueError(f"prompt {e['id']}: used_by must be generator/judge, got {e['used_by']}")
        if e["technique"] not in TECHNIQUES:
            raise ValueError(f"prompt {e['id']}: unknown technique {e['technique']}")
        for k in ANATOMY:
            if e[k] is None:
                e[k] = ""
            if not isinstance(e[k], str):
                raise ValueError(f"prompt {e['id']}: {k} must be a string")
            e[k] = e[k].strip()
        out[e["id"]] = e
    missing_ids = EXPECTED_IDS - out.keys()
    if missing_ids:
        raise ValueError(f"prompts.yaml is missing entries: {sorted(missing_ids)}")
    return out


def human_text(entry: dict) -> str:
    parts = [entry[k] for k in ("instruction", "context", "input_template", "output_indicator") if entry[k]]
    return "\n\n".join(parts)


def build_chat_prompt(path: Path, prompt_id: str, parser: PydanticOutputParser | None = None) -> ChatPromptTemplate:
    entry = load_prompts(path)[prompt_id]
    messages = []
    if entry["role"]:
        messages.append(("system", entry["role"]))
    messages.append(("human", human_text(entry)))
    tpl = ChatPromptTemplate.from_messages(messages)
    if parser is not None and "format_instructions" in tpl.input_variables:
        tpl = tpl.partial(format_instructions=parser.get_format_instructions())
    return tpl


def render_text(path: Path, prompt_id: str, part: str = "input_template", **values) -> str:
    """Render one anatomy part of an entry as plain text (used for RAG examples and DSPy docstring)."""
    return PromptTemplate.from_template(load_prompts(path)[prompt_id][part]).format(**values)


def build_retry_message(path: Path, parser: PydanticOutputParser, error: str):
    from langchain_core.messages import HumanMessage

    tpl = PromptTemplate.from_template(human_text(load_prompts(path)["json_retry_note"]))
    return HumanMessage(content=tpl.format(error=error, format_instructions=parser.get_format_instructions()))
