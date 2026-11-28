"""Subagent metrics from spidair session trees (agent_bench.subagents)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_bench.subagents import collect

FIXTURES = Path(__file__).parent / "fixtures" / "subagents"
T0 = 1_767_225_600  # 2026-01-01T00:00:00Z


def iso(offset: float) -> str:
    """ISO timestamp with millisecond precision at T0 + offset seconds."""
    from datetime import datetime, timedelta, timezone

    moment = datetime.fromtimestamp(T0, timezone.utc) + timedelta(seconds=offset)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def assistant(response: str, t: float, usage: dict, *, epoch: bool = False) -> dict:
    stamp: object = int((T0 + t) * 1000) if epoch else iso(t)
    return {
        "type": "message",
        "id": response,
        "timestamp": stamp,
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "x"}],
            "usage": usage,
            "responseId": response,
            "timestamp": int((T0 + t) * 1000),
        },
    }


def header(sid: str) -> dict:
    return {"type": "session", "version": 3, "id": sid, "timestamp": iso(-100), "cwd": "/work"}


def write_session(run_dir: Path, records: list[dict]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "session.jsonl"
    lines = [json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def usage(inp: int, out: int, cache_read: int, cache_write: int) -> dict:
    return {"input": inp, "output": out, "cacheRead": cache_read, "cacheWrite": cache_write, "totalTokens": 0}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Root run-0 (wall 100 s) with parallel subagents A (40 s) and B (60 s); B has a nested subagent C (30 s).

    Walls: root 0..100, A 10..50, B 20..80, C 30..60 (C uses epoch-ms timestamps).
    Usage (input, output, cacheRead, cacheWrite):
      root r1 (10, 5, 100, 20) at t=0; root r2 (0, 7, 200, 0) at t=100;
      A ra (3, 4, 0, 10) at t=10; B rb (2, 1, 0, 5) at t=20; C rc (1, 2, 50, 0) at t=30.
    """
    root = tmp_path / "sessions" / "proj" / "2026-01-01T00-00-00_sid" / "root-id"
    run0 = root / "run-0"
    write_session(
        run0,
        [
            header("root-id"),
            {"type": "session_info", "id": "si", "timestamp": iso(0), "name": "main"},
            assistant("r1", 0, usage(10, 5, 100, 20)),
            assistant("r2", 100, usage(0, 7, 200, 0)),
        ],
    )
    (run0 / "subagent-artifacts").mkdir()
    a = run0 / "session" / "a-id" / "run-0"
    write_session(
        a,
        [
            header("a-id"),
            {"type": "session_info", "id": "s", "timestamp": iso(10), "name": "subagent-worker-a-id"},
            assistant("ra", 10, usage(3, 4, 0, 10)),
            {"type": "message", "id": "m", "timestamp": iso(50), "message": {"role": "toolResult", "content": "ok"}},
        ],
    )
    b = run0 / "session" / "b-id" / "run-0"
    write_session(
        b,
        [
            header("b-id"),
            assistant("rb", 20, usage(2, 1, 0, 5)),
            {"type": "message", "id": "m", "timestamp": iso(80), "message": {"role": "toolResult", "content": "ok"}},
        ],
    )
    c = b / "session" / "c-id" / "run-0"
    write_session(
        c,
        [
            header("c-id"),
            assistant("rc", 30, usage(1, 2, 50, 0), epoch=True),
            {"type": "message", "id": "m", "timestamp": int((T0 + 60) * 1000), "message": {"role": "toolResult"}},
        ],
    )
    return tmp_path / "sessions"


def test_synthetic_tree_hand_computed(tree: Path) -> None:
    got = collect(tree)
    assert got is not None
    assert got["format"] == "spidair-node"
    assert got["sessions"] == 1
    assert got["runs"] == 3
    assert got["max_depth"] == 2
    # A 40 + B 60 + C 30
    assert got["subagent_time_s"] == pytest.approx(130.0)
    # crit(C)=30; crit(B)=max(0,60-30)+30=60; crit(A)=40; crit(root)=max(0,100-60)+max(40,60)=100
    assert got["critical_path_s"] == pytest.approx(100.0)
    # prompt = input + cacheRead + cacheWrite over all turns: (10+100+20)+(0+200+0)+(3+0+10)+(2+0+5)+(1+50+0)
    assert got["tokens"] == {"prompt": 401, "completion": 19, "cache_read": 350, "cache_write": 35}
    assert got["cache_hit_rate"] == pytest.approx(350 / 401, abs=1e-4)
    assert got["requests"] == 5


def test_duplicate_response_id_counted_once(tree: Path) -> None:
    """A copied turn (same responseId in another file) must not be counted twice."""
    write_session(tree / "copy" / "run-0", [assistant("r1", 0, usage(999, 999, 999, 999))])
    got = collect(tree)
    assert got is not None
    assert got["requests"] == 5
    assert got["tokens"]["completion"] == 19


def test_root_only_has_no_subagents(tmp_path: Path) -> None:
    run0 = tmp_path / "sid" / "run-0"
    write_session(run0, [header("sid"), assistant("only", 0, usage(4, 6, 10, 0)), assistant("two", 45, usage(0, 1, 0, 0))])
    got = collect(tmp_path)
    assert got is not None
    assert got["runs"] == 0
    assert got["sessions"] == 1
    assert got["max_depth"] == 0
    assert got["subagent_time_s"] == 0
    assert got["critical_path_s"] == pytest.approx(45.0)
    assert got["tokens"] == {"prompt": 14, "completion": 7, "cache_read": 10, "cache_write": 0}
    assert got["cache_hit_rate"] == pytest.approx(10 / 14, abs=1e-4)
    assert got["requests"] == 2


def test_no_sessions_returns_none(tmp_path: Path) -> None:
    assert collect(tmp_path) is None
    (tmp_path / "flat.jsonl").write_text(json.dumps(header("x")) + "\n")
    (tmp_path / "session.jsonl").write_text(json.dumps(header("x")) + "\n")  # not inside a run-N dir
    assert collect(tmp_path) is None
    assert collect(tmp_path / "missing") is None


def test_no_usage_gives_no_cache_rate(tmp_path: Path) -> None:
    write_session(tmp_path / "s" / "run-0", [header("s"), {"type": "message", "id": "u", "timestamp": iso(0), "message": {"role": "user"}}])
    got = collect(tmp_path)
    assert got is not None
    assert got["tokens"] == {"prompt": 0, "completion": 0, "cache_read": 0, "cache_write": 0}
    assert got["cache_hit_rate"] is None
    assert got["requests"] == 0


def test_engine_and_mixed_formats(tmp_path: Path) -> None:
    engine = tmp_path / "e" / "run-0"
    write_session(engine, [header("e"), assistant("e1", 0, usage(1, 1, 0, 0))])
    (engine / "events.jsonl").write_text("")
    got = collect(tmp_path)
    assert got is not None and got["format"] == "spidair-engine"

    # A Node-style nested subagent alongside the engine root gives a mixed tree.
    write_session(engine / "session" / "k" / "run-0", [header("k"), assistant("k1", 5, usage(1, 1, 0, 0))])
    got = collect(tmp_path)
    assert got is not None and got["format"] == "mixed"
    assert got["runs"] == 1


def test_unknown_format_without_markers(tmp_path: Path) -> None:
    write_session(tmp_path / "plain" / "run-0", [header("p"), assistant("p1", 0, usage(1, 1, 0, 0))])
    got = collect(tmp_path)
    assert got is not None and got["format"] == "unknown"


def test_epoch_seconds_and_fraction_digits(tmp_path: Path) -> None:
    run = tmp_path / "t" / "run-0"
    records = [
        {"type": "message", "id": "a", "timestamp": "2026-01-01T00:00:00.5Z", "message": {"role": "user"}},
        {"type": "message", "id": "b", "timestamp": "2026-01-01T00:00:10.123456Z", "message": {"role": "user"}},
        {"type": "message", "id": "c", "timestamp": T0 + 25, "message": {"role": "user"}},
    ]
    write_session(run, [header("t")] + records)
    got = collect(tmp_path)
    assert got is not None
    # first 00:00:00.5, last epoch T0+25 -> 24.5 s
    assert got["critical_path_s"] == pytest.approx(24.5)


def test_real_trimmed_session_tree() -> None:
    """A trimmed real Node tree: one root, 14 subagents nested up to depth 2 (values checked independently)."""
    got = collect(FIXTURES / "real-node")
    assert got is not None
    assert got["format"] == "spidair-node"
    assert got["sessions"] == 1
    assert got["runs"] == 14
    assert got["max_depth"] == 2
    assert got["subagent_time_s"] == pytest.approx(15507.663, abs=1e-3)
    assert got["critical_path_s"] == pytest.approx(1746.532, abs=1e-3)
    assert got["tokens"] == {"prompt": 4437155, "completion": 160863, "cache_read": 4057338, "cache_write": 379387}
    assert got["cache_hit_rate"] == pytest.approx(0.9144, abs=1e-4)
    assert got["requests"] == 209
