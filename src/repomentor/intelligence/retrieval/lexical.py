"""BM25 with identifier-aware tokens and query-local score normalization."""

import math
import re
from collections import Counter, defaultdict

TOKEN = re.compile(r"[^\W_]+(?:_[^\W_]+)*", re.UNICODE)
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def tokens(value: str) -> list[str]:
    result = []
    for word in TOKEN.findall(value):
        result.append(word.casefold())
        parts = [part for atom in word.split("_") for part in CAMEL.split(atom)]
        if len(parts) > 1:
            result.extend(part.casefold() for part in parts)
    return result


class BM25:
    def __init__(self, texts: list[str]) -> None:
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.lengths: list[int] = []
        for index, text in enumerate(texts):
            terms = tokens(text)
            self.lengths.append(len(terms))
            for token, count in Counter(terms).items():
                self.postings[token].append((index, count))
        self.average = sum(self.lengths) / max(len(texts), 1) or 1.0

    def score(self, query: str) -> dict[int, float]:
        scores: dict[int, float] = defaultdict(float)
        for token in sorted(set(tokens(query))):
            posting = self.postings.get(token, ())
            idf = math.log1p((len(self.lengths) - len(posting) + 0.5) / (len(posting) + 0.5))
            for index, count in posting:
                length = 0.25 + 0.75 * self.lengths[index] / self.average
                scores[index] += idf * count * 2.2 / (count + 1.2 * length)
        maximum = max(scores.values(), default=1.0)
        return {index: score / maximum for index, score in scores.items()}
