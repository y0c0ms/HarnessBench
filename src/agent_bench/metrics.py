"""Per-run metrics record: cost with cache rates, cache hit rate, request latency split, time split.

compute() is called once per run (runner.run_one) after usage is known and before the home and workspace
are removed. Everything here is derived from rec, the run's capture/*.json files and the harness home.
"""
from __future__ import annotations

import json
import math
import pathlib

from .pricing import Price, cost, resolved_rates


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile: sort ascending, take element ceil(p/100 * n) (1-based). None for an empty list.

    With n = 4 values, p50 is the 2nd smallest and p95 is the 4th. No interpolation.
    """
    if not values:
        return None
    s = sorted(values)
    rank = max(1, math.ceil(p / 100.0 * len(s)))
    return s[rank - 1]


def _requests(capture: pathlib.Path) -> list[dict]:
    """Captured requests that returned 200 and carry timing, in capture-file name order (name = time_ns)."""
    out = []
    for f in sorted(capture.glob("*.json")):
        d = json.loads(f.read_text())
        if d.get("status") == 200 and d.get("t_start") is not None:
            out.append(d)
    return out


def _request_stats(reqs: list[dict]) -> dict:
    durations = [r["t"] - r["t_start"] for r in reqs]
    ttfbs = [r["t_first_byte"] - r["t_start"] for r in reqs if r.get("t_first_byte") is not None]
    gap = 0.0
    for prev, nxt in zip(reqs, reqs[1:]):
        gap += nxt["t_start"] - prev["t"]
    return {"n": len(reqs),
            "p50_s": percentile(durations, 50), "p95_s": percentile(durations, 95),
            "ttfb_p50_s": percentile(ttfbs, 50), "ttfb_p95_s": percentile(ttfbs, 95),
            "model_time_s": sum(durations), "gap_time_s": gap}


def compute(rec: dict, run_dir: pathlib.Path, home: pathlib.Path, harness, pricing: dict) -> dict:
    """The metrics record for one run.

    cost: priced with pricing[rec['model']]; unpriced when the model is not in the table.
    cache: prompt_tokens includes cache reads and writes; hit_rate = cache_read / prompt, None when prompt is 0.
    requests: over capture/*.json with status 200 and t_start, in name order. duration = t - t_start;
        ttfb = t_first_byte - t_start; model_time_s = sum of durations; gap_time_s = sum over consecutive
        requests of (next t_start - previous t). Percentiles are nearest-rank (see percentile()).
    time: wall_s from the run; model_s = model_time_s; non_model_s = wall_s - model_s;
        model_share = model_s / wall_s (None when wall_s is missing or 0).
    tools / subagents: lazy imports of the transcript and subagent readers (their modules are optional here).
    """
    capture = run_dir / "capture"
    model = rec.get("model")
    price: Price | None = pricing.get(model) if model is not None else None
    usage = {"prompt_tokens": rec.get("prompt_tokens", 0), "completion_tokens": rec.get("completion_tokens", 0),
             "cache_read_tokens": rec.get("cache_read_tokens", 0), "cache_write_tokens": rec.get("cache_write_tokens", 0)}
    c = cost(usage, price)
    cost_out = {"usd": c["usd"], "priced": c["priced"], "model": model,
                "rates_per_mtok": resolved_rates(price) if price is not None else None,
                "rates_assumed": c["rates_assumed"], "uncached_input_tokens": c["uncached_input_tokens"],
                "usd_at_full_input_rate": c["usd_at_full_input_rate"]}

    prompt = usage["prompt_tokens"]
    cr = usage["cache_read_tokens"]
    cache_out = {"prompt_tokens": prompt, "cache_read_tokens": cr,
                 "cache_write_tokens": usage["cache_write_tokens"],
                 "hit_rate": (cr / prompt) if prompt else None}

    reqs = _requests(capture)
    req_out = _request_stats(reqs)

    wall = rec.get("wall_s")
    model_s = req_out["model_time_s"]
    share = (model_s / wall) if wall else None
    time_out = {"wall_s": wall, "model_s": model_s,
                "non_model_s": (wall - model_s) if wall is not None else None, "model_share": share}

    from . import transcripts   # lazy: optional module
    tools = transcripts.collect(harness.name, home, capture)
    from . import subagents     # lazy: optional module
    sub = subagents.collect(home)

    return {"cost": cost_out, "cache": cache_out, "requests": req_out, "time": time_out,
            "tools": tools, "subagents": sub}
