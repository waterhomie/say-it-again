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


def _patches(answer: str, errors: tuple[tuple[str, str], ...]) -> list[tuple[int, int, str]]:
    """Independent edits in original coordinates. The last pair (Top Fix) takes priority."""
    patches = []
    for old, new in dict.fromkeys(reversed(errors)):
        if not supported_pair(answer, old, new):
            continue
        match = re.search(rf"(?<!\w){re.escape(old)}(?!\w)", answer, re.I)
        left, right = (list(TOKEN_PATTERN.finditer(t.rstrip(" .!?,;:"))) for t in (old, new))
        if not match or not left or not right:
            continue
        # Quotes may overlap even though their actual changes don't.
        a, b = ([normalize_token(t) for t in group] for group in (left, right))
        for op, i, j, k, m in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if op == "equal" or not any(t.isalnum() or "'" in t for t in a[i:j] + b[k:m]):
                continue
            if i == j:
                pos = match.start() + (left[i-1].end() if i else left[0].start())
                start = stop = len(answer[:pos].rstrip())
            else:
                start, stop = match.start() + left[i].start(), match.start() + left[j-1].end()
            if not any((start < end and stop > begin) or start == stop == begin == end
                       for begin, end, _ in patches):
                patches.append((start, stop, token_span(new, right, k, m)))
    # A wider replacement can already supply a neighbouring insertion
    # ("listen" -> "listens to" plus "music" -> "to music"). Compare
    # complete tokens on the shared edge, independent of pair order.
    def already_included(position: int, insertion: str) -> bool:
        words = insertion.casefold().split()
        for left, right, replacement in patches:
            if left == right:
                continue
            other = replacement.casefold().split()
            if right == position and other[-len(words):] == words:
                return True
            if position <= left and not answer[position:left].strip() and other[:len(words)] == words:
                return True
        return False

    return sorted((start, stop, text) for start, stop, text in patches
                  if start != stop or not already_included(start, text))


def corrected_text(answer: str, pairs: tuple[tuple[str, str], ...]) -> str:
    """Provide a comparison baseline, never manufacture a Natural Version."""
    for start, stop, text in reversed(_patches(answer, pairs)):
        left, right = answer[:start], answer[stop:]
        if start == stop:
            text = (" " if left else "") + text + (" " if right[:1].isalnum() else "")
        elif not text:
            if right[:1].isspace():
                right = right.lstrip()
            else:
                left = left.rstrip()
        answer = left + text + right
    return answer


def fixes_agree(answer: str, fix: tuple[str, str] | None, checked: tuple[tuple[str, str], ...],
                reported: tuple[tuple[str, str], ...]) -> bool:
    """Compare the edits themselves, even if Top Fix quotes an extra subject."""
    if not fix or not checked or checked != reported:
        return False
    if fix in checked:
        return True
    headline = _patches(answer, (fix,))
    return bool(headline) and any(headline == _patches(answer, (pair,)) for pair in checked)


def _change(before: str, after: str, category: str) -> AnswerEdit:
    op = "insert" if not before else "delete" if not after else "replace"
    return AnswerEdit(op=op, text=before or after, replacement=after if op == "replace" else None,
                      category=category)


def _standalone_edits(answer: str, errors: tuple[tuple[str, str], ...], include_single: bool) -> list[AnswerEdit]:
    """Keep all verified mistakes visible even if a full rewrite was unsafe."""
    patches = _patches(answer, errors)
    if not patches or (len(patches) == 1 and not include_single):
        return []  # Only an anchored Top Fix gets an automatic client highlight.
    edits = []
    cursor = 0
    for start, stop, text in patches:
        if gap := answer[cursor:start].strip():
            edits.append(AnswerEdit(op="equal", text=gap))
        edits.append(_change(answer[start:stop], text, "correction"))
        cursor = stop
    if gap := answer[cursor:].strip():
        edits.append(AnswerEdit(op="equal", text=gap))
    return edits


def _correction_spans(answer: str, original: list[str], rewritten: list[str],
                      errors: tuple[tuple[str, str], ...], blocks):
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
        if not before or not after:
            continue
        # A valid pair can include more than twelve short words within the
        # provider's 80-character quote limit. Still require local evidence.
        if max(len(before), len(after)) > 12 and (
            max(len(quote), len(replacement)) > 80 or not supported_pair(answer, quote, replacement)
        ):
            continue
        start = _unique_start(original, before)
        if start is None:
            continue
        for op, i, j, k, m in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
            if op == "equal" or not any(t.isalnum() or "'" in t for t in before[i:j] + after[k:m]):
                continue
            # A correct replacement may also occur in a different sentence.
            # Resolve it only in the diff block containing the original error.
            for tag, a0, a1, b0, b1 in blocks:
                if tag == "equal" or not (a0 <= start + i <= start + j <= a1):
                    continue
                if op == "replace":
                    pos = _unique_start(rewritten[b0:b1], after[k:m])
                    if pos is not None:
                        yield start + i, start + j, b0 + pos, b0 + pos + m - k
                else:
                    matches = [pos for pos in range(b0, b1 - (m - k) + 1) if pos >= k
                               and rewritten[pos-k:pos-k+len(after)] == after]
                    if len(matches) == 1:
                        yield start + i, start + j, matches[0], matches[0] + m - k


def _adjacent_spans(answer: str, source: list[re.Match[str]], rewritten: list[str],
                    errors: tuple[tuple[str, str], ...], blocks):
    """Two valid repairs can change each other's quote context in a single diff block."""
    boundaries = {0: 0}
    for i, token in enumerate(source):
        boundaries[token.start()] = i
        boundaries[token.end()] = i + 1
    patches = [
        (boundaries[start], boundaries[stop], [normalize_token(t) for t in TOKEN_PATTERN.finditer(text)])
        for start, stop, text in _patches(answer, errors)
        if start in boundaries and stop in boundaries
    ]
    for op, a0, a1, b0, b1 in blocks:
        if op == "equal":
            continue
        # Only accept a complete, ordered match in this exact block. Keep
        # unrelated wording changes for the normal per-pair alignment.
        spans = []
        for start, stop, words in patches:
            if start == a0 and stop <= a1 and rewritten[b0:b0 + len(words)] == words:
                spans.append((start, stop, b0, b0 + len(words)))
                a0, b0 = stop, b0 + len(words)
        if len(spans) > 1 and (a0, b0) == (a1, b1):
            yield from spans


def build_edits(answer: str, natural_version: str | None,
                errors: tuple[tuple[str, str], ...] = (), *, include_single: bool = False) -> list[AnswerEdit]:
    """Word-level diff from the transcript to the natural version.

    Returns an ordered list of operations. ``equal`` keeps the original text,
    ``delete`` is text only in the transcript, ``insert`` is text only in the
    natural version, ``replace`` carries both.
    """
    if not natural_version:
        return _standalone_edits(answer, errors, include_single)
    source = list(TOKEN_PATTERN.finditer(answer))
    target = list(TOKEN_PATTERN.finditer(natural_version))
    if not source or not target:
        return []
    if len(source) + len(target) > MAX_EDIT_TOKENS:
        return _standalone_edits(answer, errors, include_single)
    original = [normalize_token(token) for token in source]
    rewritten = [normalize_token(token) for token in target]
    blocks = SequenceMatcher(a=original, b=rewritten, autojunk=False).get_opcodes()
    # A top fix can cover several shorter model pairs. At the same source
    # and target position, consume the full verified edit before any prefix.
    anchors = set(_correction_spans(answer, original, rewritten, errors, blocks))
    if len(set(errors)) > 1 and any(op != "equal" and max(j - i, m - k) > 1
                                    for op, i, j, k, m in blocks):
        anchors.update(_adjacent_spans(answer, source, rewritten, errors, blocks))
    anchors = sorted(anchors, key=lambda span: (span[0], span[2], -span[1], -span[3]))
    edits: list[AnswerEdit] = []

    def change(i, j, k, m, category):
        if i == j and k == m:
            return
        before = token_span(answer, source, i, j)
        after = token_span(natural_version, target, k, m)
        edits.append(_change(before, after, category))

    for op, a0, a1, b0, b1 in blocks:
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
