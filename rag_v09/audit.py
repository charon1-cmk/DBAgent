"""Audit the corpus and evidence annotations using the original chunker."""

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from rag_v05.rag_retrieve import CHUNK_CHARS, KNOWLEDGE_BASE, read_documents, split_documents


DIRECTORY = Path(__file__).resolve().parent
CORPUS = DIRECTORY / "knowledge_base"
BENCHMARK = DIRECTORY / "benchmark"
REVIEW_FIELDS = [
    "case_id", "type", "question", "filename", "chunk_id", "source_url",
    "excerpt", "expected_claim_or_gap", "verdict", "notes",
]
TYPES = {"keyword", "paraphrase", "bilingual", "similar", "multi_evidence", "insufficient"}


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def audit():
    original_documents = read_documents(KNOWLEDGE_BASE)
    original_chunks = split_documents(original_documents)
    documents = read_documents(CORPUS)
    chunks = split_documents(documents)
    index = {(chunk["source"], chunk["chunk_id"]): chunk for chunk in chunks}
    if not original_documents or not documents:
        raise ValueError("原知识库或 V0.9 知识库为空。")

    files = {}
    for document in documents:
        filename = document["source"]
        source_url = urlparse(document["source_url"] or "")
        if source_url.scheme != "https" or not source_url.netloc:
            raise ValueError(f"{filename} 缺少 HTTPS 来源。")
        files[filename] = {
            "source_url": source_url.geturl(),
            "chunks": sum(key[0] == filename for key in index),
            "sha256": sha256(CORPUS / filename),
        }

    stats = {}
    review_rows = {}
    split_targets = {}
    ids = set()
    questions = set()
    for split in ("dev", "test"):
        path = BENCHMARK / f"{split}.json"
        cases = json.loads(path.read_text(encoding="utf-8-sig"))
        counts = Counter()
        review_rows[split] = []
        split_targets[split] = set()
        for case in cases:
            case_id = case["id"]
            question = case["question"].strip()
            kind = case["type"]
            if not case_id.startswith(f"{split}-") or case_id in ids:
                raise ValueError(f"题号无效或重复：{case_id}")
            if not question or question in questions or kind not in TYPES:
                raise ValueError(f"题目为空、重复或类别无效：{case_id}")
            ids.add(case_id)
            questions.add(question)
            counts[kind] += 1
            must_have_evidence = kind != "insufficient"
            targets = case["targets"]
            if case["answerable"] is not must_have_evidence:
                raise ValueError(f"可回答标记与题型不符：{case_id}")
            if not must_have_evidence:
                reason = case["insufficiency_reason"].strip()
                if targets or not reason:
                    raise ValueError(f"资料不足题的标注无效：{case_id}")
                review_rows[split].append({
                    "case_id": case_id, "type": kind, "question": question,
                    "expected_claim_or_gap": reason,
                })
                continue

            keys = {(target["filename"], target["chunk_id"]) for target in targets}
            if len(keys) != len(targets):
                raise ValueError(f"目标证据重复：{case_id}")
            if kind == "multi_evidence" and len(keys) < 2:
                raise ValueError(f"多证据题至少要标注两个不同片段：{case_id}")
            if kind != "multi_evidence" and len(keys) != 1:
                raise ValueError(f"单证据题需要标注一段证据：{case_id}")
            split_targets[split].update(keys)
            for target in targets:
                key = (target["filename"], target["chunk_id"])
                claim = target["supports"].strip()
                if key not in index or not claim:
                    raise ValueError(f"{case_id} 的标注无效：{key}")
                chunk = index[key]
                review_rows[split].append({
                    "case_id": case_id, "type": kind, "question": question,
                    "filename": key[0], "chunk_id": key[1],
                    "source_url": chunk["source_url"], "excerpt": chunk["text"],
                    "expected_claim_or_gap": claim,
                })

        if set(counts) != TYPES:
            raise ValueError(f"{split} 没有覆盖全部题型。")
        stats[split] = {
            "cases": len(cases),
            "by_type": dict(sorted(counts.items())),
            "review_rows": len(review_rows[split]),
            "sha256": sha256(path),
        }

    if not 30 <= len(ids) <= 50:
        raise ValueError("题集总数应为 30 至 50 道。")
    shared_files = {key[0] for key in split_targets["dev"]} & {
        key[0] for key in split_targets["test"]
    }
    if shared_files:
        raise ValueError(f"开发集和测试集使用了相同的标注文档：{sorted(shared_files)}")

    original_names = {document["source"] for document in original_documents}
    unchanged = [
        name for name in sorted(original_names & files.keys())
        if sha256(KNOWLEDGE_BASE / name) == files[name]["sha256"]
    ]
    report = {
        "chunk_chars": CHUNK_CHARS,
        "original_corpus": {
            "documents": len(original_documents), "chunks": len(original_chunks),
            "unchanged_in_v09": unchanged,
        },
        "v09_corpus": {"documents": len(documents), "chunks": len(chunks), "files": files},
        "benchmark": stats,
        "shared_target_files": sorted(shared_files),
    }
    return report, review_rows


def main():
    report, review_rows = audit()
    for split, rows in review_rows.items():
        path = BENCHMARK / f"{split}_review.csv"
        if path.exists():
            annotation_fields = REVIEW_FIELDS[:-2]
            with path.open(encoding="utf-8-sig", newline="") as source:
                actual = [
                    tuple(row.get(key, "") for key in annotation_fields)
                    for row in csv.DictReader(source)
                ]
            expected = [
                tuple(str(row.get(key, "")) for key in annotation_fields)
                for row in rows
            ]
            if Counter(actual) != Counter(expected):
                raise ValueError(f"{path.name} 与当前标注有差异，请先另存原复核表再生成新表。")
            continue
        with path.open("x", encoding="utf-8-sig", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=REVIEW_FIELDS)
            writer.writeheader()
            writer.writerows(rows)

    with (BENCHMARK / "corpus_manifest.json").open("w", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
        output.write("\n")

    original = report["original_corpus"]
    corpus = report["v09_corpus"]
    print(f"本地 V0.8 知识库 {original['documents']} 篇 / {original['chunks']} 块")
    print(f"V0.9 知识库 {corpus['documents']} 篇 / {corpus['chunks']} 块")
    for split, stats in report["benchmark"].items():
        print(f"{split} {stats['cases']} 题 / {stats['review_rows']} 条复核记录")
    print("证据定位、题型覆盖与分组检查通过")


if __name__ == "__main__":
    main()
