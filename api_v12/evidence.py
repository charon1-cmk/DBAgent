"""Read a bounded, sanitized summary of a completed local request."""

import json
import os
import re
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError

from tracing_v08 import trace


MAX_TRACE_BYTES = 1024 * 1024
MAX_EVENTS = 64
TOOLS = {
    "retrieve", "query_by_dataset", "count_experiments", "get_lowest_avg_latency",
    "add", "subtract", "multiply", "get_table_schema", "list_indexes",
    "explain_query_plan", "benchmark_query", "compare_performance", "unregistered",
}
VARIANTS = ("without_index", "with_index")


class ToolStep(BaseModel):
    tool: str
    status: str
    round: int | None = Field(default=None, ge=0, le=5)
    duration_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Measurement(BaseModel):
    matched_rows: int = Field(ge=0, le=1_000_000)
    p50_ms: float = Field(ge=0, allow_inf_nan=False)
    p95_ms: float = Field(ge=0, allow_inf_nan=False)
    plans: list[str]


class DiagnosisSummary(BaseModel):
    evidence_id: str
    tool: str
    status: str
    run_id: str | None
    dataset_rows: int | None
    params: list[int] | None
    data_origin: str | None
    measurement_origin: str | None
    results_equal: bool | None
    indexed_over_unindexed_p50: float | None = Field(ge=0, allow_inf_nan=False)
    measurements: dict[str, Measurement]
    error_code: str | None


class Evidence(BaseModel):
    request_id: UUID
    steps: list[ToolStep]
    diagnoses: list[DiagnosisSummary]
    truncated: bool


def _recent_lines(path: Path):
    with path.open("rb") as handle:
        end = handle.seek(0, os.SEEK_END)
        offset = max(0, end - MAX_TRACE_BYTES)
        if offset:
            handle.seek(offset - 1)
            aligned = handle.read(1) == b"\n"
        else:
            handle.seek(0)
        raw = handle.read(MAX_TRACE_BYTES)
    lines = raw.split(b"\n")
    if offset and not aligned:
        lines = lines[1:]
    return lines[:-1]


def _plan_text(value):
    key = os.getenv("DEEPSEEK_API_KEY")
    if (
        not isinstance(value, str) or len(value) > 240 or not value.isprintable()
        or (key and key in value)
        or re.search(r"(?i)\b(?:sk|ds)-[\w-]{8,}|[a-z]:[\\/]|[\\/]", value)
    ):
        return None
    return value


def _diagnosis(row):
    evidence_id = row.get("evidence_id")
    if not isinstance(evidence_id, str) or not re.fullmatch(r"diag-[a-f0-9]{32}", evidence_id):
        return None

    measurements = {}
    values = row.get("measurements")
    if isinstance(values, dict) and row["status"] == "ok":
        for variant in VARIANTS:
            item = values.get(variant)
            if isinstance(item, dict) and isinstance(item.get("plans"), list):
                measurements[variant] = Measurement(
                    matched_rows=item.get("matched_rows"),
                    p50_ms=item.get("p50_ms"), p95_ms=item.get("p95_ms"),
                    plans=[plan for value in item["plans"][:12] if (plan := _plan_text(value))],
                )
    params = row.get("params")
    if not (
        isinstance(params, list) and len(params) == 2
        and all(type(value) is int for value in params) and 0 <= params[0] < params[1] <= 10_000
    ):
        params = None
    run_id = row.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]{8}T[0-9]{12}Z", run_id):
        run_id = None
    return DiagnosisSummary(
        evidence_id=evidence_id, tool=row["tool"], status=row["status"], run_id=run_id,
        dataset_rows=row["dataset_rows"] if row.get("dataset_rows") in (100_000, 500_000, 1_000_000) else None,
        params=params, data_origin="synthetic" if row["status"] == "ok" else None,
        measurement_origin="measured_sqlite_execution" if measurements else None,
        results_equal=row["results_equal"] if type(row.get("results_equal")) is bool else None,
        indexed_over_unindexed_p50=row.get("indexed_over_unindexed_p50") if measurements else None,
        measurements=measurements,
        error_code=row["error_code"] if row.get("error_code") in ("diagnosis_timeout", "diagnosis_failed") else None,
    )


def read_evidence(request_id: UUID):
    rows = []
    started = False
    completed = False
    for line in _recent_lines(trace.TRACE_FILE):
        try:
            row = json.loads(line)
        except (UnicodeDecodeError, ValueError):
            continue
        if not isinstance(row, dict) or row.get("request_id") != str(request_id):
            continue
        event = row.get("event")
        if event == "request.finished" and row.get("method") == "POST" and row.get("path") == "/chat":
            completed = True
        elif event == "request.started" and row.get("method") == "POST" and row.get("path") == "/chat":
            started = True
        elif event in ("tool.finished", "diagnosis.completed"):
            rows.append(row)

    if not completed:
        return None

    steps, diagnoses = [], []
    for row in rows[-MAX_EVENTS:]:
        if not isinstance(row.get("tool"), str) or row["tool"] not in TOOLS:
            continue
        if row.get("status") not in ("ok", "error"):
            continue
        try:
            if row["event"] == "tool.finished":
                steps.append(ToolStep(
                    tool=row["tool"], status=row["status"],
                    round=row.get("round"), duration_ms=row.get("duration_ms"),
                ))
            elif item := _diagnosis(row):
                diagnoses.append(item)
        except ValidationError:
            continue
    return Evidence(
        request_id=request_id, steps=steps, diagnoses=diagnoses,
        truncated=not started or len(rows) > MAX_EVENTS,
    )
