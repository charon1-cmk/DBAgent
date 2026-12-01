"""Apply a local quantized multilingual cross-encoder to the top RRF candidates."""

import argparse
from functools import lru_cache
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from rag_v09 import rrf_retriever
from rag_v09.audit import DIRECTORY, sha256


MODEL_NAME = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"
ONNX_FILE = "onnx/model_quint8_avx2.onnx"
FILES = {
    "tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    ONNX_FILE: "6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b",
}
CACHE = DIRECTORY / ".reranker-cache" / REVISION
RERANK_K = 10
MAX_TOKENS = 512


def install_models(source_directory, cache=CACHE):
    sources = {source_directory / Path(name).name: digest for name, digest in FILES.items()}
    for source, expected in sources.items():
        if not source.is_file():
            raise FileNotFoundError(f"找不到模型文件 {source}。")
        if sha256(source) != expected:
            raise ValueError(f"{source.name} 校验失败。")

    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=cache) as directory:
        for source, expected in sources.items():
            target = cache / source.name
            if not target.is_file() or sha256(target) != expected:
                staging = Path(directory) / source.name
                copyfile(source, staging)
                if sha256(staging) != expected:
                    raise ValueError(f"{source.name} 复制后校验失败。")
                staging.replace(target)
            print(f"已校验 {source.name}")


@lru_cache(maxsize=1)
def load_model():
    if any(not (CACHE / Path(name).name).is_file() for name in FILES):
        raise FileNotFoundError("找不到重排模型。请先执行 python -m rag_v09.rerank_retriever --from-dir 模型文件夹。")

    ort.disable_telemetry_events()
    tokenizer = Tokenizer.from_file(str(CACHE / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=MAX_TOKENS)
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    session = ort.InferenceSession(
        str(CACHE / Path(ONNX_FILE).name),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    return tokenizer, session


def prepare():
    load_model()
    return rrf_retriever.prepare()


def retrieve(
    query, top_k=3, *,
    candidate_k=rrf_retriever.CANDIDATE_K,
    rank_constant=rrf_retriever.RANK_CONSTANT,
    rerank_k=RERANK_K,
):
    if not isinstance(query, str) or not query.strip():
        raise ValueError("查询不能为空。")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k 必须是正整数。")
    if type(candidate_k) is not int or candidate_k < top_k:
        raise ValueError("candidate_k 必须是大于或等于 top_k 的整数。")
    if type(rerank_k) is not int or not top_k <= rerank_k <= candidate_k:
        raise ValueError("rerank_k 必须是 top_k 和 candidate_k 之间的整数。")
    if type(rank_constant) is not int or rank_constant < 1:
        raise ValueError("rank_constant 必须是正整数。")

    tokenizer, session = load_model()
    candidates = rrf_retriever.retrieve(
        query, top_k=rerank_k, candidate_k=candidate_k, rank_constant=rank_constant,
    )
    if not candidates:
        return []

    pairs = tokenizer.encode_batch([(query.strip(), hit["text"]) for hit in candidates])
    feed = {
        "input_ids": np.asarray([pair.ids for pair in pairs], dtype=np.int64),
        "attention_mask": np.asarray([pair.attention_mask for pair in pairs], dtype=np.int64),
    }
    scores = session.run(["logits"], feed)[0][:, 0]
    scored = [
        {**hit, "score": float(score), "rrf_rank": rank, "rrf_score": hit["score"]}
        for rank, (hit, score) in enumerate(zip(candidates, scores, strict=True), start=1)
    ]
    # Equal logits retain the initial RRF ordering.
    return sorted(scored, key=lambda hit: -hit["score"])[:top_k]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从本地文件安装 V0.9 重排模型")
    parser.add_argument("--from-dir", type=Path, required=True, help="两个模型文件所在目录")
    args = parser.parse_args()
    try:
        install_models(args.from_dir)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
