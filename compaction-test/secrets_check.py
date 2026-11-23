"""Credential check over the compaction-test results. Prints only True or False, never a matched value.

It does not read the owner's auth file (that would break the rule). It looks for credential shapes and for leftovers:
  - no auth.json file and no private HOME left under runs/
  - no OAuth or API-key shaped token, no bearer header line, no refresh or access token field name in any result file
"""
import pathlib
import re
import sys

ROOT = pathlib.Path("/home/yocoms/projects/agent-harness-bench/compaction-test")
PATTERNS = {
    "anthropic_key_shape": re.compile(rb"sk-ant-[A-Za-z0-9_\-]{8,}"),
    "bearer_header": re.compile(rb"[Bb]earer\s+[A-Za-z0-9_\-\.]{20,}"),
    "token_field_name": re.compile(rb'"(access_token|refresh_token|accessToken|refreshToken|apiKey|x-api-key)"\s*:\s*"[^"]{12,}"'),
    "authorization_header_value": re.compile(rb'(?i)"authorization"\s*:\s*"[^"]{12,}"'),
}
TEXT_SUFFIX = {".json", ".jsonl", ".txt", ".log", ".md", ".csv", ".py", ".mjs"}


def main() -> int:
    leftovers = [p for p in ROOT.rglob("auth.json")] + [p for p in ROOT.rglob("home") if p.is_dir() and p.parent.name.startswith(("A-", "B-", "C-", "D-"))]
    print("no_auth_json_left:", not any(p.name == "auth.json" for p in leftovers))
    print("no_private_home_left:", not any(p.name == "home" for p in leftovers))
    hits = {name: False for name in PATTERNS}
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in TEXT_SUFFIX:
            continue
        if path.parent.name == "snap" or "snap" in path.parts or "node_modules" in path.parts:
            continue  # the frozen code snapshot, not a result file
        data = path.read_bytes()
        for name, pat in PATTERNS.items():
            if not hits[name] and pat.search(data):
                hits[name] = True
    for name, found in hits.items():
        print(f"{name}_present:", found)
    clean = not any(hits.values()) and not any(p.name == "auth.json" for p in leftovers)
    print("result_files_credential_free:", clean)
    return 0


if __name__ == "__main__":
    sys.exit(main())
