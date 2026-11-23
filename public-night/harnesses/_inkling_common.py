"""Settings shared by the two public-night adapters (pi-inkling and spidair-inkling). Files starting with "_" are not
loaded as harnesses. Both harnesses get the same provider and model block, the same environment and the same prompt.
"""
MODEL_ID = "inkling-2-mini"
PROVIDER = "llama-swap"

# config/model-profiles.json profile inkling-2-mini, written the way buildModelsConfig writes it. The launcher has no
# compat entry for cachingStyle "prefix-cache", so there is no compat block. Thinking is not set: each harness uses
# its own default for a reasoning model.
PROFILE = {
    "id": MODEL_ID,
    "reasoning": True,
    "contextWindow": 131072,
    "maxTokens": 65536,
    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
}


def models_json(proxy_url):
    """models.json for one run. The base URL is the run's logging proxy (the sandbox relay), /v1 included."""
    return {"providers": {PROVIDER: {"baseUrl": f"{proxy_url}/v1", "api": "openai-completions",
                                     "apiKey": "none", "models": [PROFILE]}}}


# Same environment for both: no update check, no telemetry, no network start-up.
COMMON_ENV = {"PI_SKIP_VERSION_CHECK": "1", "PI_TELEMETRY": "0", "PI_OFFLINE": "1"}
