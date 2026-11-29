"""Obligation sentences with numbers, and which profile setting each one is about.

"Records must be kept for at least five years" -> 5 years -> record_retention_years.
Fixed text patterns, no language model: every match can be traced to the words
that caused it, and the officer sees the sentence itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15,
                "twenty": 20, "thirty": 30, "sixty": 60, "ninety": 90}
_NUM = r"(\d[\d,]*(?:\.\d+)?|" + "|".join(WORD_NUMBERS) + r")"
DURATION = re.compile(_NUM + r"\s*(?:\(\d+\)\s*)?(?:calendar\s+|working\s+|business\s+)?(hours?|days?|months?|years?)\b",
                      re.I)
AMOUNT_BEFORE = re.compile(r"(?:USD|EUR|US\$|\$|€)(?:\s*/\s*(?:USD|EUR))?\s?(\d[\d,. ]*\d|\d)", re.I)
AMOUNT_AFTER = re.compile(r"(\d[\d,]*\d|\d)\s?(?:USD|EUR)\b", re.I)
UNITS = {"hour": "hours", "day": "days", "month": "months", "year": "years"}


@dataclass
class Obligation:
    sentence: str
    number: float
    unit: str        # hours | days | months | years | USD
    phrase: str      # the words the number came from

    @property
    def value(self):
        return int(self.number) if float(self.number).is_integer() else self.number


def _number(raw: str) -> float:
    raw = raw.strip().lower()
    if raw in WORD_NUMBERS:
        return float(WORD_NUMBERS[raw])
    return float(raw.replace(",", "").replace(" ", ""))


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text or "").strip()
    # split after . ! ? or ; followed by a space and a capital letter or digit
    parts = re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9\"“(])", text)
    return [p.strip() for p in parts if p.strip()]


def _has_word(sentence: str, word: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(word.lower()) + r"(?![a-z])", sentence.lower()) is not None


def extract(text: str, obligation_words: list[str]) -> list[Obligation]:
    found = []
    for s in sentences(text):
        if not any(_has_word(s, w) for w in obligation_words):
            continue
        for m in DURATION.finditer(s):
            found.append(Obligation(s, _number(m.group(1)), UNITS[m.group(2).lower().rstrip("s")], m.group(0)))
        for rx in (AMOUNT_BEFORE, AMOUNT_AFTER):
            for m in rx.finditer(s):
                found.append(Obligation(s, _number(m.group(1)), "USD", m.group(0).strip()))
    return found


def matches(ob: Obligation, settings: dict) -> list[str]:
    """Setting names this obligation is about: right unit, and a word from every group."""
    out = []
    for name, rule in settings.items():
        if rule.get("unit") != ob.unit:
            continue
        if all(any(_has_word(ob.sentence, w) for w in group) for group in rule.get("words", [])):
            out.append(name)
    return out
