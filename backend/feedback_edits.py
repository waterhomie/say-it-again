"""Local word alignment shared by review annotations and the Top Fix fallback."""

from __future__ import annotations

from difflib import SequenceMatcher
import re

from .feedback_guard import changes_facts, supported_pair, wording_only
from .schemas import AnswerEdit


MAX_EDIT_TOKENS = 600
TOKEN_PATTERN = re.compile(r"[^\W_]+(?:['’][^\W_]+)*|[^\s\w]|_")


def normalize_token(token: re.Match[str]) -> str:
    return token.group().lower().replace("’", "'")


def token_span(text: str, tokens: list[re.Match[str]], start: int, end: int) -> str:
    if start == end:
        return ""
    return text[tokens[start].start():tokens[end - 1].end()]


def _unique_start(words: list[str], tokens: list[str]) -> int | None:
    matches = [i for i in range(len(words)) if words[i:i + len(tokens)] == tokens]
    return matches[0] if len(matches) == 1 else None


def _correction_spans(answer: str, original: list[str], rewritten: list[str], errors: tuple[tuple[str, str], ...]):
    """Locate just the changes inside explicit pairs, not adjacent stylistic edits."""
    for quote, replacement in errors:
        if wording_only(quote, replacement) or (
            changes_facts(quote, replacement) and not supported_pair(answer, quote, replacement)
        ):
            continue
        before, after = (
            [normalize_token(t) for t in TOKEN_PATTERN.finditer(phrase.rstrip(" .!?,"))]
            for phrase in (quote, replacement)
        )
        if not before or not after or max(len(before), len(after)) > 12:
            continue
        start = _unique_start(original, before)
        if start is None:
            continue
        target = _unique_start(rewritten, after)
        for op, i, j, k, m in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
            if op == "equal" or not any(t.isalnum() or "'" in t for t in before[i:j] + after[k:m]):
                continue
            if target is not None:
                yield start + i, start + j, target + k, target + m
            elif op == "replace":
                # "who teach me" → "who taught me", but the full rewrite
                # also dropped "who". Accept only a unique replacement
                # inside the same global diff block as the exact source.
                pos = _unique_start(rewritten, after[k:m])
                if pos is not None:
                    yield start + i, start + j, pos, pos + m - k


def build_edits(answer: str, natural_version: str | None,
                errors: tuple[tuple[str, str], ...] = ()) -> list[AnswerEdit]:
    """Word-level diff from the transcript to the natural version.

    Returns an ordered list of operations. ``equal`` keeps the original text,
    ``delete`` is text only in the transcript, ``insert`` is text only in the
    natural version, ``replace`` carries both.
    """
    if not natural_version:
        return []
    source = list(TOKEN_PATTERN.finditer(answer))
    target = list(TOKEN_PATTERN.finditer(natural_version))
    if not source or not target or len(source) + len(target) > MAX_EDIT_TOKENS:
        return []
    original = [normalize_token(token) for token in source]
    rewritten = [normalize_token(token) for token in target]
    matcher = SequenceMatcher(a=original, b=rewritten, autojunk=False)
    # A top fix can cover several shorter model pairs. At the same source
    # and target position, consume the full verified edit before any prefix.
    anchors = sorted(set(_correction_spans(answer, original, rewritten, errors)),
                     key=lambda span: (span[0], span[2], -span[1], -span[3]))
    edits: list[AnswerEdit] = []

    def change(i, j, k, m, category):
        if i == j and k == m:
            return
        before = token_span(answer, source, i, j)
        after = token_span(natural_version, target, k, m)
        op = "insert" if not before else "delete" if not after else "replace"
        edits.append(AnswerEdit(op=op, text=before or after, replacement=after if op == "replace" else None,
                                category=category))

    for op, a0, a1, b0, b1 in matcher.get_opcodes():
        if op == "equal":
            edits.append(AnswerEdit(op="equal", text=token_span(answer, source, a0, a1)))
            continue
        for i, j, k, m in anchors:
            if a0 <= i <= j <= a1 and b0 <= k <= m <= b1:
                change(a0, i, b0, k, "suggestion")
                change(i, j, k, m, "correction")
                a0, b0 = j, m
        change(a0, a1, b0, b1, "suggestion")
    return edits


def confirmed_pairs(answer: str, natural: str, errors: tuple[tuple[str, str], ...]):
    """Don't promote a word that only occurs in an unrelated clause."""
    for before, after in errors:
        if (not re.search(r'["“”\r\n<>]', before + after)
                and re.search(rf"(?<!\w){re.escape(after)}(?!\w)", natural, re.I)
                and any(edit.category == "correction" for edit in build_edits(answer, natural, ((before, after),)))):
            yield before, after
