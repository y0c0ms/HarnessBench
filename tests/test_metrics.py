import pathlib
import shutil
import sys
import types

import pytest

from agent_bench import metrics
from agent_bench.pricing import Price

FIXTURE = pathlib.Path(__file__).resolve().parent / "fixtures" / "metrics"

# Real usage from four chat completions (prompt 7244+7849+8322+9278, completion 93+94+151+194), cache fields 0.
REC = {"harness": "omp", "model": "qwen3.6-35b-fast", "wall_s": 30.0,
       "prompt_tokens": 32693, "completion_tokens": 532, "cache_read_tokens": 0, "cache_write_tokens": 0}


class _Harness:
    name = "omp"


@pytest.fixture
def side_modules(monkeypatch):
    """transcripts and subagents are read from other modules; stand in for them so compute() can run."""
    tr = types.ModuleType("agent_bench.transcripts")
    tr.calls = []
    tr.collect = lambda harness, home, capture: (tr.calls.append((harness, capture)) or {"bash": 3})
    sa = types.ModuleType("agent_bench.subagents")
    sa.collect = lambda home: None
    monkeypatch.setitem(sys.modules, "agent_bench.transcripts", tr)
    monkeypatch.setitem(sys.modules, "agent_bench.subagents", sa)
    return tr, sa


@pytest.fixture
def run_dir(tmp_path):
    d = tmp_path / "run"
    shutil.copytree(FIXTURE, d)
    return d


def test_percentile_is_nearest_rank_and_none_when_empty():
    assert metrics.percentile([], 50) is None
    assert metrics.percentile([2.0, 4.0, 3.0, 5.0], 50) == 3.0    # sorted 2,3,4,5 -> rank ceil(2) = 2nd
    assert metrics.percentile([2.0, 4.0, 3.0, 5.0], 95) == 5.0    # rank ceil(3.8) = 4th
    assert metrics.percentile([1.0], 95) == 1.0
    assert metrics.percentile(list(range(1, 11)), 50) == 5        # rank 5
    assert metrics.percentile(list(range(1, 11)), 95) == 10       # rank ceil(9.5) = 10


def test_request_latency_split_matches_hand_computed_values(run_dir, side_modules):
    # fixture: successes with durations 2,4,3,5 s; ttfb 0.5,1.0,0.8,1.5 s; gaps 102->104, 108->109, 112->115
    out = metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})
    r = out["requests"]
    assert r["n"] == 4                       # the 429 and the GET /v1/models (no timing) are excluded
    assert r["p50_s"] == 3.0 and r["p95_s"] == 5.0
    assert r["ttfb_p50_s"] == pytest.approx(0.8) and r["ttfb_p95_s"] == pytest.approx(1.5)
    assert r["model_time_s"] == pytest.approx(14.0)
    assert r["gap_time_s"] == pytest.approx(2.0 + 1.0 + 3.0)


def test_time_split(run_dir, side_modules):
    t = metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})["time"]
    assert t["wall_s"] == 30.0
    assert t["model_s"] == pytest.approx(14.0)
    assert t["non_model_s"] == pytest.approx(16.0)
    assert t["model_share"] == pytest.approx(14.0 / 30.0)


def test_no_requests_gives_none_percentiles_and_zero_time(tmp_path, side_modules):
    d = tmp_path / "empty"
    (d / "capture").mkdir(parents=True)
    r = metrics.compute(REC, d, tmp_path, _Harness(), {})["requests"]
    assert r == {"n": 0, "p50_s": None, "p95_s": None, "ttfb_p50_s": None, "ttfb_p95_s": None,
                 "model_time_s": 0.0, "gap_time_s": 0.0}


def test_cost_unpriced_model_is_null_not_zero(run_dir, side_modules):
    c = metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})["cost"]
    assert c["usd"] is None and c["priced"] is False and c["rates_per_mtok"] is None
    assert c["model"] == "qwen3.6-35b-fast" and c["uncached_input_tokens"] == 32693


def test_cost_priced_model_with_assumed_cache_rates(run_dir, side_modules):
    pricing = {"qwen3.6-35b-fast": Price(input=1.0, output=4.0)}
    c = metrics.compute(REC, run_dir, run_dir / "home", _Harness(), pricing)["cost"]
    assert c["usd"] == pytest.approx((32693 * 1.0 + 532 * 4.0) / 1e6)
    assert c["usd_at_full_input_rate"] == pytest.approx(c["usd"])
    assert c["rates_assumed"] is True
    assert c["rates_per_mtok"] == {"input": 1.0, "output": 4.0, "cache_read": 1.0, "cache_write": 1.0}
    assert c["priced"] is True


def test_cache_block_and_hit_rate(run_dir, side_modules):
    rec = dict(REC, cache_read_tokens=8000, cache_write_tokens=0)
    cache = metrics.compute(rec, run_dir, run_dir / "home", _Harness(), {})["cache"]
    assert cache == {"prompt_tokens": 32693, "cache_read_tokens": 8000, "cache_write_tokens": 0,
                     "hit_rate": pytest.approx(8000 / 32693)}
    none_rate = metrics.compute(dict(REC, prompt_tokens=0), run_dir, run_dir / "home", _Harness(), {})["cache"]
    assert none_rate["hit_rate"] is None


def test_tools_and_subagents_come_from_their_modules(run_dir, side_modules):
    tr, sa = side_modules
    out = metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})
    assert out["tools"] == {"bash": 3}
    assert tr.calls == [("omp", run_dir / "capture")]
    assert out["subagents"] is None
    sa.collect = lambda home: {"count": 2}
    assert metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})["subagents"] == {"count": 2}


def test_missing_side_module_is_an_error_not_swallowed(run_dir, monkeypatch):
    monkeypatch.setitem(sys.modules, "agent_bench.transcripts", None)   # import of it fails
    with pytest.raises(ImportError):
        metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})


def test_record_has_exactly_the_documented_keys(run_dir, side_modules):
    out = metrics.compute(REC, run_dir, run_dir / "home", _Harness(), {})
    assert set(out) == {"cost", "cache", "requests", "time", "tools", "subagents"}
    assert set(out["cost"]) == {"usd", "priced", "model", "rates_per_mtok", "rates_assumed",
                                "uncached_input_tokens", "usd_at_full_input_rate"}
    assert set(out["cache"]) == {"prompt_tokens", "cache_read_tokens", "cache_write_tokens", "hit_rate"}
    assert set(out["requests"]) == {"n", "p50_s", "p95_s", "ttfb_p50_s", "ttfb_p95_s", "model_time_s", "gap_time_s"}
    assert set(out["time"]) == {"wall_s", "model_s", "non_model_s", "model_share"}
