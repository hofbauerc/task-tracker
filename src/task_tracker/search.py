"""Full-text search and fuzzy title matching over the in-memory vault."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .vault import Item, Kind


@dataclass
class SearchHit:
    item: Item
    snippet: str  # plain text, matches wrapped in HL_START/HL_END
    offset: int  # character offset of the first match in item.body (-1 = title only)


HL_START, HL_END = "\x02", "\x03"


def full_text_search(
    items: list[Item],
    query: str,
    kinds: set[Kind] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 500,
) -> list[SearchHit]:
    words = [w for w in query.lower().split() if w]
    if not words:
        return []
    hits: list[SearchHit] = []
    for item in items:
        if kinds and item.kind not in kinds:
            continue
        d = item.created.date()
        if date_from and d < date_from:
            continue
        if date_to and d > date_to:
            continue
        title_l, body_l = item.title.lower(), item.body.lower()
        if not all(w in title_l or w in body_l for w in words):
            continue
        offset = -1
        for w in words:
            pos = body_l.find(w)
            if pos != -1 and (offset == -1 or pos < offset):
                offset = pos
        hits.append(SearchHit(item, _snippet(item.body, offset, words), offset))
    hits.sort(key=lambda h: h.item.created, reverse=True)
    return hits[:limit]


def _snippet(body: str, offset: int, words: list[str], width: int = 140) -> str:
    if offset < 0:
        text = body.strip().replace("\n", " ")[:width]
    else:
        start = max(0, offset - width // 3)
        text = body[start : start + width].replace("\n", " ")
        if start > 0:
            text = "…" + text
        if start + width < len(body):
            text += "…"
    lower = text.lower()
    marks: list[tuple[int, int]] = []
    for w in words:
        i = lower.find(w)
        while i != -1:
            marks.append((i, i + len(w)))
            i = lower.find(w, i + len(w))
    if not marks:
        return text
    marks.sort()
    merged = [marks[0]]
    for s, e in marks[1:]:
        if s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    out, last = [], 0
    for s, e in merged:
        out += [text[last:s], HL_START, text[s:e], HL_END]
        last = e
    out.append(text[last:])
    return "".join(out)


def fuzzy_score(query: str, title: str) -> float | None:
    """Score how well `query` matches `title`; None = no match. Higher is better.

    Every whitespace-separated token must appear in the title as a subsequence.
    Contiguous and word-start matches score higher.
    """
    tokens = query.lower().split()
    t = title.lower()
    if not tokens:
        return 0.0
    score = 0.0
    for tok in tokens:
        pos = t.find(tok)
        if pos != -1:
            score += 10 + len(tok) * 2
            if pos == 0 or not t[pos - 1].isalnum():
                score += 8
            continue
        # subsequence fallback
        i, run, prev = 0, 0, -2
        for ch in tok:
            j = t.find(ch, i)
            if j == -1:
                return None
            run += 1 if j == prev + 1 else 0
            if j == 0 or not t[j - 1].isalnum():
                score += 2
            prev, i = j, j + 1
        score += run + 1
    return score - len(t) * 0.05


def quick_switch(items: list[Item], query: str, limit: int = 50) -> list[Item]:
    if not query.strip():
        return sorted(items, key=lambda i: i.mtime, reverse=True)[:limit]
    scored = [(s, i) for i in items if (s := fuzzy_score(query, i.title)) is not None]
    scored.sort(key=lambda p: (-p[0], -p[1].mtime))
    return [i for _, i in scored[:limit]]
