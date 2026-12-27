"""Text anonymizer to reduce LLM look-ahead bias and identity leakage in evals."""

from __future__ import annotations

import re
from collections.abc import Iterable

_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)


def anonymize_for_eval(
    text: str,
    *,
    entities: Iterable[str] = (),
    identifiers: Iterable[str] = (),
    mask_dates: bool = True,
    mask_urls: bool = False,
) -> str:
    """Mask entities, identifiers, URLs, and dates before LLM evaluation.

    Longest terms are replaced first to prevent partial-match leftovers.
    """
    masked = text

    if mask_urls:
        masked = _URL_RE.sub("[URL]", masked)

    # Build a single longest-first alternation so entity names like "Acme Corp"
    # win over shorter identifiers like "ACME", while identifiers win on equal
    # length (e.g. "(ACME)" -> "[ID]").
    rules: list[tuple[int, int, str, str]] = []
    for identifier in {item.strip() for item in identifiers if item and item.strip()}:
        rules.append((len(identifier), 0, rf"\b{re.escape(identifier)}\b", "[ID]"))
    for entity in {item.strip() for item in entities if item and item.strip()}:
        rules.append((len(entity), 1, re.escape(entity), "[ENTITY]"))

    if rules:
        rules.sort(key=lambda item: (-item[0], item[1]))
        replacements = {f"g{idx}": rep for idx, (_, _, _, rep) in enumerate(rules)}
        combined = re.compile(
            "|".join(f"(?P<g{idx}>{pat})" for idx, (_, _, pat, _) in enumerate(rules)),
            flags=re.IGNORECASE,
        )
        masked = combined.sub(
            lambda m: replacements[m.lastgroup] if m.lastgroup is not None else m.group(0),
            masked,
        )

    if mask_dates:
        masked = _ISO_DATE_RE.sub("[DATE]", masked)
        masked = _YEAR_RE.sub("[YEAR]", masked)

    return masked
