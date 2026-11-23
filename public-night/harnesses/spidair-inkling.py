"""spidair (frozen snapshot of yoc-harness HEAD, made by prepare-snapshot.sh at night-run start) on llama-swap inkling-2-mini.

PN_SNAPSHOT is the snapshot dir (contains spidair-frozen/bin/spidair.mjs). SPIDAIR_PROFILE=headless selects the
launcher's headless profile (config/profiles.json): no engine, no UI, no optional tools; safety, redaction, the
thinking guard, cache control and the compaction guard stay on. The launcher's own jiti cache is pre-filled by
prepare-snapshot.sh (node spidair.mjs --warm).
SPIDAIR_EFFORT_LADDER is passed to the launcher only when the bench environment sets it (the dev gate arms). It is
unset by default. The run never sets it itself.
Sessions are kept in <HOME>/session (--session-dir), the same as pi-inkling.
The launcher keeps the models.json this adapter writes (SPIDAIR_KEEP_MODELS=1).
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _inkling_common import COMMON_ENV, MODEL_ID, PROVIDER, models_json  # noqa: E402

from agent_bench import sandbox  # noqa: E402
from agent_bench.adapter import Harness  # noqa: E402

PROFILE = "headless"
LADDER_ENV = "SPIDAIR_EFFORT_LADDER"


def _snapshot_bin() -> pathlib.Path:
    snap = os.environ.get("PN_SNAPSHOT")
    if not snap:
        raise RuntimeError("PN_SNAPSHOT is not set (run-night.sh sets it)")
    return pathlib.Path(snap) / "spidair-frozen" / "bin" / "spidair.mjs"


class SpidairInkling(Harness):
    name, label, icon_emoji, icon_ascii, executable, protocol = "spidair-inkling", "spidair", "S", "spidair", "spidair", "openai"
    settings_support = frozenset()
    _session_dir: pathlib.Path | None = None   # set by write_config for the cell that is about to run

    def find(self, explicit):
        p = _snapshot_bin()
        return str(p) if p.exists() else None

    def install_roots(self, binary: str) -> list[str]:
        return list(dict.fromkeys([*sandbox.install_roots(binary), str(_snapshot_bin().parents[1])]))

    def write_config(self, home: pathlib.Path, provider, proxy_url: str, settings: dict) -> None:
        d = home / ".config/spidair/agent"
        d.mkdir(parents=True, exist_ok=True)
        (d / "models.json").write_text(json.dumps(models_json(proxy_url), indent=2))
        self._session_dir = home / "session"
        self._session_dir.mkdir(parents=True, exist_ok=True)

    def env(self, home: pathlib.Path, proxy_url: str, settings: dict) -> dict:
        out = super().env(home, proxy_url, settings)
        out.update(COMMON_ENV)
        out.update({"SPIDAIR_AGENT_DIR": str(home / ".config/spidair/agent"), "SPIDAIR_KEEP_MODELS": "1",
                    "SPIDAIR_PROFILE": PROFILE})
        if os.environ.get(LADDER_ENV):
            out[LADDER_ENV] = os.environ[LADDER_ENV]
        return out

    def command(self, binary: str, provider, prompt: str) -> list[str]:
        # no --thinking flag: the launcher and Pi defaults apply, the same as for pi-inkling
        if self._session_dir is None:
            raise RuntimeError("write_config must run before command")
        return [binary, "-p", "--session-dir", str(self._session_dir), "--provider", PROVIDER,
                "--model", MODEL_ID, prompt]


HARNESS = SpidairInkling()
