"""Preserve the Windows project's actual V0.8 files locally."""

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent.parent
REQUIRED = {
    "api_v08/main.py",
    "graph_v06/rag_agent_v08.py",
    "tracing_v08/trace.py",
    "rag_v05/rag_retrieve.py",
    "evaluation_v08/check_trace.py",
    "evaluation_v08/cases.json",
    "evaluation_v08/batch_report.json",
    "evaluation_v08/evaluation_summary.json",
    "evaluation_v08/offline_boundary_report.json",
    "evaluation_v08/recorded_runs.txt",
    "logs/traces.jsonl",
}
PROJECT_PATTERNS = [
    "agent_loop_v05.py", "add_tool.py", "experiments_db.py", "init_demo_db.py",
    "experiments.db", "demo_experiments.sqlite3", "install_tracing_v08.py",
    "api_v07/*.py", "api_v08/*.py", "graph_v06/*.py", "tracing_v08/*.py",
    "rag_v05/*.py", "rag_v05/requirements.txt", "rag_v05/knowledge_base/*.md",
    "rag_v05/knowledge_base/*.txt", "evaluation_v08/*.py", "evaluation_v08/*.json",
]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(root):
    missing = sorted(name for name in REQUIRED if not (root / name).is_file())
    if missing:
        raise FileNotFoundError("缺少 V0.8 文件 " + ", ".join(missing))

    destination = root / "v08_baseline"
    if destination.exists():
        raise FileExistsError(f"基线快照已存在 {destination}")

    files = {root / name for name in REQUIRED}
    files.update(
        path for pattern in PROJECT_PATTERNS for path in root.glob(pattern) if path.is_file()
    )

    with TemporaryDirectory(prefix="dbagent-v08-", dir=root) as directory:
        staged = Path(directory) / "baseline"
        staged.mkdir()
        manifest = {}
        for source in sorted(files):
            relative = source.relative_to(root)
            copy = staged / relative
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, copy)
            manifest[relative.as_posix()] = digest(copy)

        for source in files:
            if digest(source) != manifest[source.relative_to(root).as_posix()]:
                raise RuntimeError(f"复制时源文件发生变化，请结束写入后重试 {source}")

        info = {
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "sha256": manifest,
        }
        (staged / "manifest.json").write_text(
            json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        staged.rename(destination)
    return destination, len(files)


if __name__ == "__main__":
    try:
        destination, file_count = snapshot(ROOT)
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error))
    print(f"V0.8 快照 {destination}，共 {file_count} 个源文件")
