"""BM25 over the same text chunks used by FAISS."""

import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from math import log1p
from statistics import mean

from rag_v05.rag_retrieve import read_documents, split_documents
from rag_v09.audit import CORPUS


K1 = 1.2
B = 0.75
TOKENIZER = "NFKC/casefold, ASCII words and Han bigrams"
HAN_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
TOKENS = re.compile(HAN_RUN.pattern + r"|[a-z0-9_]+")


def tokenize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    tokens = []
    for token in TOKENS.findall(text):
        if len(token) > 1 and HAN_RUN.fullmatch(token):
            tokens.extend(token[index:index + 2] for index in range(len(token) - 1))
        else:
            tokens.append(token)
    return tokens


class BM25Index:
    def __init__(self, chunks):
        if not chunks:
            raise ValueError("V0.9 知识库为空。")
        self.chunks = chunks
        self.postings = defaultdict(list)
        lengths = []
        for position, chunk in enumerate(chunks):
            tokens = tokenize(chunk["text"])
            lengths.append(len(tokens))
            for term, frequency in Counter(tokens).items():
                self.postings[term].append((position, frequency))

        average = mean(lengths) or 1.0
        self.length_factors = [K1 * (1 - B + B * length / average) for length in lengths]
        self.idf = {
            term: log1p((len(chunks) - len(posting) + 0.5) / (len(posting) + 0.5))
            for term, posting in self.postings.items()
        }

    def search(self, query, top_k):
        scores = defaultdict(float)
        for term in sorted(set(tokenize(query))):
            posting = self.postings.get(term)
            if posting is None:
                continue
            weight = self.idf[term]
            for position, frequency in posting:
                scores[position] += weight * (
                    frequency * (K1 + 1) / (frequency + self.length_factors[position])
                )

        ranked = sorted(scores, key=lambda position: (-scores[position], position))
        return [
            {**self.chunks[position], "score": scores[position]}
            for position in ranked[:top_k]
        ]


@lru_cache(maxsize=1)
def build_index():
    return BM25Index(split_documents(read_documents(CORPUS)))


def retrieve(query, top_k=3):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("查询不能为空。")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k 必须是正整数。")
    return build_index().search(query, top_k)
