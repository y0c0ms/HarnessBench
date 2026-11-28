"""Subagent metrics from a spidair session tree.

A spidair session tree is a directory of Pi-format ``session.jsonl`` files, one per *run*. A run lives in a
directory named ``run-N``. A top-level session is ``<session-dir>/<session-id>/run-0/session.jsonl``; a subagent
spawned by a run is nested under the parent run's ``session/`` directory::

    <session-dir>/<session-id>/run-0/session.jsonl                      root (run-0)
    <session-dir>/<session-id>/run-0/session/<child-id>/run-0/session.jsonl   subagent of the root
    <session-dir>/<session-id>/run-0/subagent-artifacts/<child-id>_*   artifacts written by the Node side

Engine versus Node layout: the Rust engine (``spidair-session``) writes the same Pi-compatible ``session.jsonl``
record shape, and the same ``type``/``message``/``usage`` fields. Its own subagent runs (``spidair-subagents``)
differ: they are ``<agent_dir>/subagents/runs/run-<8 hex>/{output.md,events.jsonl}``, children run with
``--no-session`` and so write no ``session.jsonl``, and there is no ``subagent-artifacts`` directory. Those
engine runs are invisible to this scan. A ``session.jsonl`` is labelled:

- ``node``: nested under a ``session/`` directory, or its run directory holds ``subagent-artifacts``, or a
  ``session_info`` name starts with ``subagent-``;
- ``engine``: its run directory holds ``events.jsonl`` or ``output.md``, or its name is ``run-`` plus 8 hex
  digits with at least one letter.

The tree ``format`` is ``spidair-node`` / ``spidair-engine`` when only one label occurs, ``mixed`` when both do,
and ``unknown`` when neither does.

Definitions (seconds, floats; ``collect`` rounds to 3 decimals):

- A run's wall time is its last timestamp minus its first. Timestamps are taken from every record except the
  ``session`` header (the header of a ported session can predate its entries); a record without ``timestamp``
  falls back to ``message.timestamp``. Timestamps are ISO strings or epoch numbers (ms when > 1e11).
- ``subagent`` runs are the run directories nested under another run. Roots are the other run directories.
  Only ``run-N`` directories holding a ``session.jsonl`` count.
- ``max_depth``: the deepest subagent nesting; a root's direct child is depth 1; 0 when there are none.
- ``subagent_time_s``: the sum of the wall times of all subagent runs (parallel runs add up).
- ``critical_path_s``: ``crit(run) = self(run) + max(crit(child))`` over direct children, where
  ``self(run) = max(0, wall(run) - max(wall(child)))``. A run with no children has ``crit = wall``. The value is
  ``max(crit(root))`` over the roots, which equals ``crit(root)`` for a single root with or without subagents.
- ``tokens``: summed over assistant messages with a ``usage`` object in every run file, each turn counted once.
  Turns with a ``responseId`` are de-duplicated across files; turns without one are counted per record.
  ``prompt = input + cacheRead + cacheWrite`` (all input-side tokens), ``completion = output``,
  ``cache_read = cacheRead``, ``cache_write = cacheWrite``.
- ``cache_hit_rate``: ``cache_read / prompt``, or None when ``prompt`` is 0.
- ``requests``: the number of counted assistant turns.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RUN_RE = re.compile(r"^run-\d+$")
ENGINE_RUN_RE = re.compile(r"^run-[0-9a-f]{8}$")
_FRACTION_RE = re.compile(r"\.(\d+)")
_USAGE_FIELDS = ("input", "output", "cacheRead", "cacheWrite")


@dataclass
class _Run:
    path: Path
    parent: _Run | None = None
    children: list[_Run] = field(default_factory=list)
    depth: int = 0
    wall: float = 0.0
    labels: set[str] = field(default_factory=set)
    usages: list[tuple[str | None, dict]] = field(default_factory=list)


def _to_seconds(value: Any) -> float | None:
    """Epoch seconds from an ISO 8601 string or an epoch number (ms when > 1e11)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number / 1000.0 if abs(number) > 1e11 else number
    if isinstance(value, str) and value:
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        # fromisoformat takes 3 or 6 fraction digits on every supported Python: pad or cut to 6.
        text = _FRACTION_RE.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.timestamp()
    return None


def _count(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _read_run(run: _Run) -> None:
    """Fills the wall time, labels and assistant usages of one run from its session.jsonl."""
    session = run.path / "session.jsonl"
    stamps: list[float] = []
    names: list[str] = []
    try:
        handle = session.open(encoding="utf-8", errors="replace")
    except OSError:
        return
    with handle:
        for number, line in enumerate(handle):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            kind = record.get("type")
            if kind == "session_info" and isinstance(record.get("name"), str):
                names.append(record["name"])
            if kind == "session" and number == 0:
                continue
            message = record.get("message") if isinstance(record.get("message"), dict) else {}
            for candidate in (record.get("timestamp"), message.get("timestamp")):
                moment = _to_seconds(candidate)
                if moment is not None:
                    stamps.append(moment)
                    break
            usage = message.get("usage")
            if kind == "message" and message.get("role") == "assistant" and isinstance(usage, dict):
                response = message.get("responseId")
                run.usages.append((response if isinstance(response, str) else None, usage))
    if stamps:
        run.wall = max(stamps) - min(stamps)
    if any(name.startswith("subagent-") for name in names):
        run.labels.add("node")
    if (run.path / "subagent-artifacts").is_dir():
        run.labels.add("node")
    if run.path.parent.parent.name == "session":
        run.labels.add("node")
    if (run.path / "events.jsonl").is_file() or (run.path / "output.md").is_file():
        run.labels.add("engine")
    if ENGINE_RUN_RE.match(run.path.name) and re.search(r"[a-f]", run.path.name):
        run.labels.add("engine")


def _critical(run: _Run) -> float:
    if not run.children:
        return run.wall
    longest = max(child.wall for child in run.children)
    own = max(0.0, run.wall - longest)
    return own + max(_critical(child) for child in run.children)


def _format(labels: set[str]) -> str:
    if labels == {"node"}:
        return "spidair-node"
    if labels == {"engine"}:
        return "spidair-engine"
    if {"node", "engine"} <= labels:
        return "mixed"
    return "unknown"


def collect(home: Path) -> dict | None:
    """Subagent metrics from every ``run-N/session.jsonl`` under ``home``, or None when there is none.

    The returned dict has the keys ``format``, ``sessions``, ``runs``, ``max_depth``, ``subagent_time_s``,
    ``critical_path_s``, ``tokens``, ``cache_hit_rate`` and ``requests``; the meanings are in the module
    docstring. Malformed lines and unreadable files are skipped.
    """
    home = Path(home)
    if not home.is_dir():
        return None
    runs: dict[Path, _Run] = {}
    for dirpath, _dirnames, filenames in os.walk(home):
        here = Path(dirpath)
        if "session.jsonl" in filenames and RUN_RE.match(here.name):
            runs[here] = _Run(here)
    if not runs:
        return None

    for path in sorted(runs, key=lambda p: len(p.parts)):
        run = runs[path]
        run.parent = next((runs[a] for a in path.parents if a in runs), None)
        if run.parent is not None:
            run.depth = run.parent.depth + 1
            run.parent.children.append(run)
        _read_run(run)

    roots = [run for run in runs.values() if run.parent is None]
    subs = [run for run in runs.values() if run.parent is not None]
    labels: set[str] = set()
    for run in runs.values():
        labels |= run.labels

    seen: set[str] = set()
    totals = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    requests = 0
    for run in runs.values():
        for response, usage in run.usages:
            if response is not None:
                if response in seen:
                    continue
                seen.add(response)
            requests += 1
            for key in _USAGE_FIELDS:
                totals[key] += _count(usage.get(key))

    prompt = totals["input"] + totals["cacheRead"] + totals["cacheWrite"]
    cache_read = totals["cacheRead"]
    return {
        "format": _format(labels),
        "sessions": len(roots),
        "runs": len(subs),
        "max_depth": max((run.depth for run in subs), default=0),
        "subagent_time_s": round(sum(run.wall for run in subs), 3),
        "critical_path_s": round(max(_critical(root) for root in roots), 3),
        "tokens": {
            "prompt": prompt,
            "completion": totals["output"],
            "cache_read": cache_read,
            "cache_write": totals["cacheWrite"],
        },
        "cache_hit_rate": round(cache_read / prompt, 4) if prompt else None,
        "requests": requests,
    }
