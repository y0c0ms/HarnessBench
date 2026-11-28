import sys
import textwrap

import pytest

from agent_bench import config as cfgmod
from agent_bench.pricing import Price, cost

USAGE = {"prompt_tokens": 1000, "completion_tokens": 50, "cache_read_tokens": 600, "cache_write_tokens": 100}


def test_cache_reads_and_writes_bill_at_their_own_rates():
    # prompt_tokens includes the cached tokens: 300 are uncached
    c = cost(USAGE, Price(input=2.0, output=8.0, cache_read=0.2, cache_write=2.5))
    assert c["uncached_input_tokens"] == 300
    assert c["usd"] == pytest.approx((300 * 2.0 + 600 * 0.2 + 100 * 2.5 + 50 * 8.0) / 1e6)   # 0.00137
    assert c["usd_at_full_input_rate"] == pytest.approx((1000 * 2.0 + 50 * 8.0) / 1e6)       # 0.0024
    assert c["priced"] is True and c["rates_assumed"] is False


def test_missing_cache_rates_fall_back_to_input_and_say_so():
    c = cost(USAGE, Price(input=2.0, output=8.0))
    assert c["rates_assumed"] is True
    assert c["usd"] == pytest.approx((300 * 2.0 + 600 * 2.0 + 100 * 2.0 + 50 * 8.0) / 1e6)  # 0.0024
    assert c["usd"] == pytest.approx(c["usd_at_full_input_rate"])


def test_only_one_cache_rate_given_still_flags_assumed():
    c = cost(USAGE, Price(input=2.0, output=8.0, cache_read=0.2))
    assert c["rates_assumed"] is True


def test_unknown_model_is_unpriced_not_zero():
    c = cost(USAGE, None)
    assert c["usd"] is None and c["priced"] is False and c["usd_at_full_input_rate"] is None
    assert c["uncached_input_tokens"] == 300


def test_uncached_never_negative_when_cache_exceeds_prompt():
    c = cost({"prompt_tokens": 10, "completion_tokens": 0, "cache_read_tokens": 15, "cache_write_tokens": 0},
             Price(input=1.0, output=1.0))
    assert c["uncached_input_tokens"] == 0


# ---------- [pricing] in config ----------

def _cfg(tmp_path, extra):
    p = tmp_path / "bench.toml"
    p.write_text(textwrap.dedent("""
        [provider]
        model = "m"
        openai_base_url = "https://x/v1"
        api_key_env = "K"
    """) + textwrap.dedent(extra))
    return cfgmod.load(p)


def test_no_pricing_section_gives_empty_table(tmp_path):
    assert _cfg(tmp_path, "").pricing == {}


def test_pricing_tables_parse_with_optional_cache_rates(tmp_path):
    c = _cfg(tmp_path, """
        [pricing."qwen3.6-35b"]
        input = 0.5
        output = 2
        cache_read = 0.05
        cache_write = 0.6

        [pricing."plain-model"]
        input = 1.0
        output = 3.0
    """)
    assert c.pricing["qwen3.6-35b"] == Price(input=0.5, output=2.0, cache_read=0.05, cache_write=0.6)
    assert c.pricing["plain-model"] == Price(input=1.0, output=3.0)


def test_unquoted_dotted_model_id_is_rejected_with_a_hint(tmp_path):
    with pytest.raises(cfgmod.ConfigError, match="quote dotted"):
        _cfg(tmp_path, """
            [pricing.qwen3.6-35b]
            input = 0.5
            output = 2
        """)


def test_pricing_rates_must_be_non_negative_numbers(tmp_path):
    with pytest.raises(cfgmod.ConfigError, match="non-negative"):
        _cfg(tmp_path, '[pricing."m"]\ninput = -1\noutput = 2\n')
    with pytest.raises(cfgmod.ConfigError, match="non-negative"):
        _cfg(tmp_path, '[pricing."m"]\ninput = "1"\noutput = 2\n')


def test_pricing_requires_input_and_output(tmp_path):
    with pytest.raises(cfgmod.ConfigError, match="missing required key 'output'"):
        _cfg(tmp_path, '[pricing."m"]\ninput = 1\n')


def test_pricing_unknown_key_is_reported(tmp_path):
    with pytest.raises(cfgmod.ConfigError, match="unknown keys"):
        _cfg(tmp_path, '[pricing."m"]\ninput = 1\noutput = 2\ncache = 3\n')
