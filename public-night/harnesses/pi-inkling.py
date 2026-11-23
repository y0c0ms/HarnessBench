"""Pi 1.6.0 on llama-swap inkling-2-mini (local model, no cloud, no login).

The Pi binary comes from PN_PI_BIN (default: the bench's tools/pi install). The run's models.json is written
into the private HOME. No auth file is copied: the llama-swap provider takes no key.
Sessions are kept in <HOME>/session (Pi --session-dir), so stop reasons, errors and usage survive the run.
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _inkling_common import COMMON_ENV, MODEL_ID, PROVIDER, models_json  # noqa: E402

from agent_bench import sandbox  # noqa: E402
from agent_bench.adapter import Harness  # noqa: E402

DEFAULT_PI = "/home/yocoms/projects/agent-harness-bench/tools/pi/node_modules/.bin/pi"


class PiInkling(Harness):
    name, label, icon_emoji, icon_ascii, executable, protocol = "pi-inkling", "Pi 1.6.0", "π", "pi", "pi", "openai"
    settings_support = frozenset()
    _session_dir: pathlib.Path | None = None   # set by write_config for the cell that is about to run

    def find(self, explicit):
        p = pathlib.Path(os.environ.get("PN_PI_BIN", DEFAULT_PI))
        return str(p) if p.exists() else None

    def install_roots(self, binary: str) -> list[str]:
        return sandbox.install_roots(binary)

    def write_config(self, home: pathlib.Path, provider, proxy_url: str, settings: dict) -> None:
        d = home / ".pi/agent"
        d.mkdir(parents=True, exist_ok=True)
        (d / "models.json").write_text(json.dumps(models_json(proxy_url), indent=2))
        self._session_dir = home / "session"
        self._session_dir.mkdir(parents=True, exist_ok=True)

    def env(self, home: pathlib.Path, proxy_url: str, settings: dict) -> dict:
        out = super().env(home, proxy_url, settings)
        out.update(COMMON_ENV)
        return out

    def command(self, binary: str, provider, prompt: str) -> list[str]:
        # no --thinking flag: Pi's default for a reasoning model applies (recorded from the captured request)
        if self._session_dir is None:
            raise RuntimeError("write_config must run before command")
        return [binary, "-p", "--session-dir", str(self._session_dir), "--provider", PROVIDER,
                "--model", MODEL_ID, prompt]


HARNESS = PiInkling()
