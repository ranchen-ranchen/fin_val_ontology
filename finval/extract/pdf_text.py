"""PDF word extraction and row grouping helpers."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

import pymupdf


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Row:
    words: list[Word]
    y: float

    @property
    def text(self) -> str:
        return "".join(w.text for w in self.words)


def page_words(page: pymupdf.Page) -> list[Word]:
    return [
        Word(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]))
        for w in page.get_text("words")
    ]


def is_margin_word(word: Word, page_height: float) -> bool:
    """Header/footer page numbers and running titles."""
    if word.y1 < 65 or word.y0 > page_height - 55:
        return True
    if word.text in {"比亚迪股份有限公司"}:
        return True
    return False


def group_rows(words: Iterable[Word], y_tol: float = 3.2) -> list[Row]:
    ordered = sorted(words, key=lambda w: (w.yc, w.x0))
    rows: list[list[Word]] = []
    centers: list[float] = []
    for word in ordered:
        if not rows:
            rows.append([word])
            centers.append(word.yc)
            continue
        if abs(word.yc - centers[-1]) <= y_tol:
            rows[-1].append(word)
            # update running center (simple mean)
            centers[-1] = sum(w.yc for w in rows[-1]) / len(rows[-1])
        else:
            rows.append([word])
            centers.append(word.yc)
    out: list[Row] = []
    for row_words, center in zip(rows, centers):
        row_words.sort(key=lambda w: w.x0)
        out.append(Row(row_words, center))
    return out


_NUM_RE = re.compile(r"^\(?-?[\d,，]+(?:\.\d+)?\)?%?$")


def looks_numeric(text: str) -> bool:
    t = text.strip().replace(" ", "").replace("　", "")
    if t in {"-", "—", "–", "—", "－"}:
        return True
    return bool(_NUM_RE.match(t))


def parse_number(text: str) -> float | None:
    """Parse a Chinese financial-report number.

    Handles thousands separators, full-width commas, parentheses negatives,
    trailing percent signs and the dash-as-zero convention.
    """
    t = (text or "").strip().replace(" ", "").replace("　", "")
    if t in {"", "-", "—", "–", "－", "—"}:
        return 0.0 if t else None
    t = t.replace(",", "").replace("，", "")
    percent = t.endswith("%")
    if percent:
        t = t[:-1]
    negative = False
    if t.startswith("(") and t.endswith(")"):
        negative = True
        t = t[1:-1]
    elif t.startswith("(") or t.endswith(")"):
        # malformed / split parenthesis: strip and keep sign
        negative = True
        t = t.strip("()")
    try:
        value = float(t)
    except ValueError:
        return None
    return -value if negative else value


def merge_row_tokens(row: Row, value_left: float) -> tuple[str, str, dict[float, str]]:
    """Split a row into label, note-ref and numeric column tokens.

    Returns ``(label, note_ref, {right_edge: number_token})``.  Numeric tokens
    are assigned to columns later by their right edge.
    """
    label_parts: list[str] = []
    note_ref = ""
    numeric: list[Word] = []
    for word in row.words:
        if word.x1 < value_left - 5:
            if looks_numeric(word.text):
                note_ref = note_ref or word.text
            else:
                label_parts.append(word.text)
        else:
            numeric.append(word)
    # Join split parentheses such as "(1,553,315" + ")".
    merged: list[Word] = []
    for word in numeric:
        if merged and merged[-1].text.startswith("(") and ")" not in merged[-1].text:
            prev = merged[-1]
            merged[-1] = Word(
                prev.x0, prev.y0, max(prev.x1, word.x1), max(prev.y1, word.y1),
                prev.text + word.text,
            )
        elif merged and word.text == ")" and merged[-1].text.startswith("("):
            prev = merged[-1]
            merged[-1] = Word(
                prev.x0, prev.y0, max(prev.x1, word.x1), max(prev.y1, word.y1),
                prev.text + word.text,
            )
        else:
            merged.append(word)
    columns: dict[float, str] = {}
    for word in merged:
        if looks_numeric(word.text):
            columns[word.x1] = word.text
    return "".join(label_parts), note_ref, columns


def cluster_right_edges(
    tokens: list[float], tolerance: float = 9.0, min_count: int = 5
) -> list[float]:
    """Cluster right-edge x positions; return cluster centers sorted ascending."""
    if not tokens:
        return []
    xs = sorted(tokens)
    clusters: list[list[float]] = [[xs[0]]]
    for x in xs[1:]:
        if x - clusters[-1][-1] <= tolerance:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    centers = [sum(c) / len(c) for c in clusters]
    counts = [len(c) for c in clusters]
    keep = [(c, n) for c, n in zip(centers, counts) if n >= min_count]
    if not keep:
        keep = list(zip(centers, counts))
    return [c for c, _ in keep]
