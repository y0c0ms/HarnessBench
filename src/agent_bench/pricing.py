"""Cost of one run from its token usage and a per-model price table. Stdlib only.

Token convention: the proxy's prompt_tokens INCLUDES cache reads and cache writes. So the part billed at the
plain input rate is max(prompt - cache_read - cache_write, 0).
"""
from __future__ import annotations

import dataclasses


@dataclasses.dataclass(frozen=True)
class Price:
    input: float                        # USD per million uncached input tokens
    output: float                       # USD per million completion tokens
    cache_read: float | None = None     # USD per million cache-read tokens; None = use the input rate
    cache_write: float | None = None    # USD per million cache-write tokens; None = use the input rate


def cost(usage: dict, price: Price | None) -> dict:
    """Price one run.

    usage: keys prompt_tokens, completion_tokens, cache_read_tokens, cache_write_tokens (missing keys count as 0).
    price: the model's Price, or None when the model is not in the table.

    Returns {usd, priced, uncached_input_tokens, usd_at_full_input_rate, rates_assumed}.
    usd is None and priced is False when price is None. rates_assumed is True when a cache rate was missing
    and the input rate was used in its place. usd_at_full_input_rate prices every prompt token at the input rate
    (what the run would cost with no cache discount); it is None when unpriced.
    """
    prompt = int(usage.get("prompt_tokens", 0) or 0)
    completion = int(usage.get("completion_tokens", 0) or 0)
    cache_read = int(usage.get("cache_read_tokens", 0) or 0)
    cache_write = int(usage.get("cache_write_tokens", 0) or 0)
    uncached = max(prompt - cache_read - cache_write, 0)
    if price is None:
        return {"usd": None, "priced": False, "uncached_input_tokens": uncached,
                "usd_at_full_input_rate": None, "rates_assumed": False}
    cr_rate = price.cache_read if price.cache_read is not None else price.input
    cw_rate = price.cache_write if price.cache_write is not None else price.input
    assumed = price.cache_read is None or price.cache_write is None
    usd = (uncached * price.input + cache_read * cr_rate + cache_write * cw_rate + completion * price.output) / 1e6
    full = (prompt * price.input + completion * price.output) / 1e6
    return {"usd": usd, "priced": True, "uncached_input_tokens": uncached,
            "usd_at_full_input_rate": full, "rates_assumed": assumed}


def resolved_rates(price: Price) -> dict:
    """The rates actually applied, per million tokens (missing cache rates filled with the input rate)."""
    return {"input": price.input, "output": price.output,
            "cache_read": price.cache_read if price.cache_read is not None else price.input,
            "cache_write": price.cache_write if price.cache_write is not None else price.input}
