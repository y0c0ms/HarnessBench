"""Configuration: one TOML file. Nothing about a specific provider, host, or task set is hard-coded."""
from __future__ import annotations

import dataclasses
import pathlib
import tomllib

from .pricing import Price

DEFAULT_PROMPT = (
    "Read TASK.md in the current directory and complete the task. Work only in this directory. "
    "Before you finish, run `python3 -m pytest -q` and make it pass."
)
DEFAULT_GRADE = ["python3", "-m", "pytest", "-q", "-p", "no:cacheprovider"]


class ConfigError(ValueError):
    pass


@dataclasses.dataclass
class Provider:
    name: str
    model: str
    openai_base_url: str            # OpenAI-compatible, must serve /v1/chat/completions and /v1/models
    anthropic_base_url: str | None  # Anthropic-compatible (/v1/messages). Enables the claude harness.
    api_key_env: str                # NAME of the environment variable holding the key. The key itself is never written to disk.
    upstream: str = "key"           # "key": the proxy injects api_key_env's key. "anthropic-passthrough": the harness's own credential goes to anthropic_base_url unchanged

    @property
    def passthrough(self) -> bool:
        return self.upstream == "anthropic-passthrough"


@dataclasses.dataclass
class Judge:
    enabled: bool
    api: str                        # "openai" or "anthropic"
    base_url: str
    model: str
    api_key_env: str
    rubric: str | None              # path to a rubric file; default rubric is built in


@dataclasses.dataclass
class Config:
    path: pathlib.Path
    provider: Provider
    judge: Judge | None
    tasks_dir: pathlib.Path
    harness_dir: pathlib.Path       # folder of harness plugin files (one .py per harness)
    settings_file: pathlib.Path     # general settings (settings.toml), applied to every harness that supports them
    settings: dict                  # values in effect when the config was loaded; a run records them
    task_filter: list[str] | None   # None = all tasks in tasks_dir
    harnesses: list[str]
    reps: int
    max_sessions: int
    timeout_s: int
    retry_failed: int
    attempts: int                   # attempts per job, all of them (no stop-on-pass); 1 = single run
    work_dir: pathlib.Path
    prompt: str
    grade_cmd: list[str]
    keep_workspaces: bool
    icons: str                      # "emoji" or "ascii"
    binaries: dict[str, str]        # optional explicit executable per harness
    pricing: dict[str, Price] = dataclasses.field(default_factory=dict)   # [pricing.<model-id>] tables, USD per million tokens


def _load_settings(path: pathlib.Path) -> dict:
    from . import settings as settingsmod
    try:
        return settingsmod.load(path)
    except settingsmod.SettingsError as e:
        raise ConfigError(f"settings: {e}")


def _opt_url(v: str | None) -> str | None:
    return v.rstrip("/") if v else None


def _req(d: dict, key: str, where: str):
    if key not in d or d[key] in ("", None):
        raise ConfigError(f"{where}: missing required key '{key}'")
    return d[key]


def _load_pricing(raw: dict) -> dict[str, Price]:
    out: dict[str, Price] = {}
    for model, t in raw.get("pricing", {}).items():
        where = f"[pricing.{model}]"
        if not isinstance(t, dict) or ("input" not in t and "output" not in t):
            # an unquoted dotted id such as qwen3.6-35b parses as nested tables: the first key is not a rate
            raise ConfigError(f"{where}: no rates here; quote dotted model ids, e.g. [pricing.\"qwen3.6-35b\"]")
        rates = {}
        for k in ("input", "output", "cache_read", "cache_write"):
            if k not in t:
                if k in ("input", "output"):
                    raise ConfigError(f"{where}: missing required key '{k}'")
                continue
            v = t[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise ConfigError(f"{where}: '{k}' must be a non-negative number (USD per million tokens)")
            rates[k] = float(v)
        extra = set(t) - {"input", "output", "cache_read", "cache_write"}
        if extra:
            raise ConfigError(f"{where}: unknown keys {sorted(extra)}")
        out[model] = Price(**rates)
    return out


def load(path: str | pathlib.Path) -> Config:
    path = pathlib.Path(path).resolve()
    if not path.exists():
        raise ConfigError(f"config not found: {path}")
    raw = tomllib.loads(path.read_text())
    base = path.parent

    def rel(p: str) -> pathlib.Path:
        q = pathlib.Path(p).expanduser()
        return q if q.is_absolute() else (base / q)

    p = raw.get("provider", {})
    upstream = p.get("upstream", "key")
    if upstream not in ("key", "anthropic-passthrough"):
        raise ConfigError("[provider] upstream must be 'key' or 'anthropic-passthrough'")
    passthrough = upstream == "anthropic-passthrough"
    if passthrough and not p.get("anthropic_base_url"):
        raise ConfigError("[provider] upstream 'anthropic-passthrough' needs anthropic_base_url")
    provider = Provider(
        name=p.get("name", "provider"),
        model=_req(p, "model", "[provider]"),
        openai_base_url=(p.get("openai_base_url", "") if passthrough else _req(p, "openai_base_url", "[provider]")).rstrip("/"),
        anthropic_base_url=_opt_url(p.get("anthropic_base_url")),
        api_key_env="" if passthrough else _req(p, "api_key_env", "[provider]"),
        upstream=upstream,
    )

    j = raw.get("judge", {})
    judge = None
    if j.get("enabled", False):
        api = j.get("api", "openai")
        if api not in ("openai", "anthropic"):
            raise ConfigError("[judge] api must be 'openai' or 'anthropic'")
        judge = Judge(enabled=True, api=api,
                      base_url=_req(j, "base_url", "[judge]").rstrip("/"),
                      model=_req(j, "model", "[judge]"),
                      api_key_env=_req(j, "api_key_env", "[judge]"),
                      rubric=str(rel(j["rubric"])) if j.get("rubric") else None)

    r = raw.get("run", {})
    harnesses = r.get("harnesses", [])   # empty: choose at start with the tick list, or pass --harness
    tasks = r.get("tasks", ["all"])
    icons = r.get("icons", "emoji")
    if icons not in ("emoji", "ascii"):
        raise ConfigError("[tui] icons must be 'emoji' or 'ascii'")
    grade = r.get("grade_cmd", DEFAULT_GRADE)
    return Config(
        path=path,
        provider=provider,
        judge=judge,
        tasks_dir=rel(r.get("tasks_dir", "tasks")),
        harness_dir=rel(r.get("harness_dir", "harnesses")),
        settings_file=rel(r.get("settings_file", "settings.toml")),
        settings=_load_settings(rel(r.get("settings_file", "settings.toml"))),
        task_filter=None if tasks == ["all"] else list(tasks),
        harnesses=list(harnesses),
        reps=int(r.get("reps", 1)),
        max_sessions=int(r.get("max_sessions", 4)),
        timeout_s=int(r.get("timeout_s", 1500)),
        attempts=max(1, int(r.get("attempts", 1))),
        retry_failed=int(r.get("retry_failed", 0)),
        work_dir=rel(r.get("work_dir", "runs")),
        prompt=r.get("prompt", DEFAULT_PROMPT),
        grade_cmd=list(grade),
        keep_workspaces=bool(r.get("keep_workspaces", False)),
        icons=icons,
        binaries={k: str(v) for k, v in raw.get("binaries", {}).items()},
        pricing=_load_pricing(raw),
    )
