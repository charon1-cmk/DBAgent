import argparse
import re
from functools import lru_cache
from pathlib import Path

import faiss
import numpy as np
from fastembed import TextEmbedding


ROOT = Path(__file__).resolve().parent
KNOWLEDGE_BASE = ROOT / "knowledge_base"
MODEL_CACHE = ROOT / ".model-cache"
MODEL_NAME = "BAAI/bge-small-zh-v1.5"
QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："
CHUNK_CHARS = 350


def read_documents(directory=KNOWLEDGE_BASE):
    documents = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
            continue

        text = path.read_text(encoding="utf-8-sig").strip()
        source_url = None
        first_line, _, rest = text.partition("\n")
        if first_line.startswith("来源："):
            source_url = first_line.removeprefix("来源：").strip() or None
            text = rest.strip()

        if text:
            documents.append({
                "source": path.name,
                "source_url": source_url,
                "text": text,
            })
    return documents


def split_documents(documents):
    chunks = []
    for document in documents:
        chunk_id = 1
        for paragraph in re.split(r"\n\s*\n", document["text"]):
            paragraph = paragraph.strip()
            for start in range(0, len(paragraph), CHUNK_CHARS):
                text = paragraph[start:start + CHUNK_CHARS].strip()
                if text:
                    chunks.append({
                        "source": document["source"],
                        "source_url": document["source_url"],
                        "chunk_id": chunk_id,
                        "text": text,
                    })
                    chunk_id += 1
    return chunks


def embed_texts(model, texts):
    vectors = np.ascontiguousarray(list(model.embed(texts)), dtype=np.float32)
    faiss.normalize_L2(vectors)
    return vectors


@lru_cache(maxsize=1)
def build_index():
    chunks = split_documents(read_documents())
    if not chunks:
        raise ValueError("knowledge_base 中没有可检索的 TXT 或 Markdown 文本。")

    model = TextEmbedding(
        model_name=MODEL_NAME,
        cache_dir=str(MODEL_CACHE),
        threads=2,
        providers=["CPUExecutionProvider"],
    )
    vectors = embed_texts(model, [chunk["text"] for chunk in chunks])
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return model, index, chunks


def retrieve(query, top_k=3):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("查询不能为空。")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k 必须是正整数。")

    model, index, chunks = build_index()
    query_vector = embed_texts(model, [QUERY_INSTRUCTION + query.strip()])
    scores, positions = index.search(query_vector, min(top_k, len(chunks)))

    results = []
    for position, score in zip(positions[0], scores[0]):
        result = chunks[int(position)].copy()
        result["score"] = float(score)
        results.append(result)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在本地数据库知识库中检索文档片段")
    parser.add_argument("query", nargs="?", help="要检索的问题")
    parser.add_argument("--top-k", type=int, default=3, help="返回的文本块数")
    args = parser.parse_args()

    query = args.query if args.query is not None else input("请输入检索问题：")
    try:
        results = retrieve(query, top_k=args.top_k)
    except (ValueError, OSError) as error:
        parser.exit(1, f"检索失败：{error}\n")

    for rank, result in enumerate(results, start=1):
        print(f"\n第 {rank} 条 | 相似度 {result['score']:.4f}")
        print(f"文档 {result['source']} | 文本块 {result['chunk_id']}")
        if result["source_url"]:
            print("来源", result["source_url"])
        print(result["text"])
