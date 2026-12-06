"""Load lexicon.yaml and match its labels against runs of words."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.layout.types import Word
from app.normalise.text import fold

LEXICON_PATH = Path(__file__).with_name("lexicon.yaml")


def _compile(patterns: list[str]) -> list[re.Pattern]:
    return [re.compile(rf"(?<![a-z0-9]){p}(?![a-z0-9])") for p in patterns]


@dataclass
class Lexicon:
    raw: dict

    def patterns(self, group: str, key: str | None = None) -> list[re.Pattern]:
        return _cached(self, group, key)

    def words(self, key: str) -> set[str]:
        return {fold(str(x)) for x in self.raw[key]}


_CACHE: dict[tuple[str, str | None], list[re.Pattern]] = {}


def _cached(lex: Lexicon, group: str, key: str | None) -> list[re.Pattern]:
    k = (group, key)
    if k not in _CACHE:
        src = lex.raw[group] if key is None else lex.raw[group][key]
        _CACHE[k] = _compile([str(p) for p in src])
    return _CACHE[k]


@lru_cache
def load_lexicon() -> Lexicon:
    return Lexicon(yaml.safe_load(LEXICON_PATH.read_text(encoding="utf-8")))


class TextRun:
    """A run of words with a folded string and the offset where each word starts in it."""

    def __init__(self, words: list[Word]):
        self.words = words
        parts, self.starts = [], []
        pos = 0
        for w in words:
            f = fold(w.text)
            self.starts.append(pos)
            parts.append(f)
            pos += len(f) + 1
        self.folded = " ".join(parts)

    def search(self, patterns: list[re.Pattern]) -> list[re.Match]:
        out = []
        for p in patterns:
            out.extend(p.finditer(self.folded))
        return out

    def label_end(self, patterns: list[re.Pattern]) -> int | None:
        """End offset of the furthest label match ('Client / Customer:' ends after 'customer')."""
        ends = [m.end() for m in self.search(patterns)]
        return max(ends) if ends else None

    def first_start(self, patterns: list[re.Pattern], after: int = 0) -> int | None:
        starts = [m.start() for m in self.search(patterns) if m.start() >= after]
        return min(starts) if starts else None

    def word_index_at(self, offset: int) -> int:
        """Index of the first word that starts at or after `offset`."""
        for i, s in enumerate(self.starts):
            if s >= offset:
                return i
        return len(self.words)

    def words_between(self, start: int, end: int | None = None) -> list[Word]:
        i = self.word_index_at(start)
        j = len(self.words) if end is None else self.word_index_at(end)
        return self.words[i:j]


SEPARATOR_RE = re.compile(r"^[^\w]+$")  # any token without letters or digits (OCR may read ':' as '+')


def strip_separators(words: list[Word]) -> list[Word]:
    i = 0
    while i < len(words) and SEPARATOR_RE.match(words[i].text):
        i += 1
    return words[i:]
