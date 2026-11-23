#!/bin/bash
# Freezes a yoc-harness commit for one night run. Called by run-night.sh at the start of the run.
# Usage: [SPIDAIR_COMMIT=<commit>] prepare-snapshot.sh DEST_DIR [--allow-dirty]
#   default (SPIDAIR_COMMIT unset): archive HEAD. Refuses when tracked files are modified, unless --allow-dirty.
#   SPIDAIR_COMMIT=<commit>: the baseline arm. Archives that commit, skips the tracked-files check, and labels the
#   snapshot "baseline". A commit that does not exist exits 5 before anything is written.
# Writes DEST/spidair-frozen (the commit's tree, dependencies from the lockfile, jiti cache filled by --warm),
# DEST/print-startup.txt (headless smoke test, no model call) and DEST/snapshot.json (the results header: commit,
# label, profile, packages and tools the headless profile loads).
set -euo pipefail
PN=/home/yocoms/projects/agent-harness-bench/public-night
SRC=/home/yocoms/projects/yoc-harness
PROFILE=headless
ALLOWED_TOOLS="read bash edit write"
DEST=${1:?usage: prepare-snapshot.sh DEST_DIR [--allow-dirty]}
ALLOW=${2:-}
SNAP=$DEST/spidair-frozen

if [ -n "${SPIDAIR_COMMIT:-}" ]; then
  LABEL=baseline
  TARGET=$SPIDAIR_COMMIT
else
  LABEL=head
  TARGET=HEAD
fi

cd "$SRC"
if ! HEAD_SHA=$(git rev-parse --verify --quiet "$TARGET^{commit}"); then
  echo "refusing: $TARGET is not a commit in $SRC" >&2
  exit 5
fi
mkdir -p "$DEST"
STATUS=$(git status --short)
TRACKED=$(git status --porcelain --untracked-files=no)
if [ "$LABEL" = head ]; then
  echo "yoc-harness HEAD: $HEAD_SHA"
else
  echo "yoc-harness baseline commit: $HEAD_SHA (SPIDAIR_COMMIT=$TARGET; tracked-files check skipped)"
fi
echo "git status --short:"
printf '%s\n' "${STATUS:-<clean>}"
if [ "$LABEL" = head ] && [ -n "$TRACKED" ] && [ "$ALLOW" != "--allow-dirty" ]; then
  echo "refusing: tracked files have uncommitted changes. Commit them, or pass --allow-dirty (HEAD is tested either way)" >&2
  exit 3
fi

rm -rf "$SNAP"
git archive "$HEAD_SHA" --prefix=spidair-frozen/ | tar -x -C "$DEST"
cd "$SNAP"
DEPS=npm-ci
if npm ci --ignore-scripts --no-audit --no-fund >"$DEST/npm-ci.log" 2>&1; then
  echo "dependencies: npm ci --ignore-scripts from package-lock.json"
else
  DEPS=copied-live-node_modules
  echo "npm ci failed (see $DEST/npm-ci.log). Copying the live node_modules: its state is NOT verified." >&2
  cp -a "$SRC/node_modules" "$SNAP/"
fi

SMOKE_HOME=$(mktemp -d /tmp/pn-smoke-XXXXXX)
ENVC=(env -i HOME="$SMOKE_HOME" PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 TERM=dumb)

# jiti cache: fill it once per snapshot, so no run pays the transform cost
set +e
"${ENVC[@]}" timeout 600 node "$SNAP/bin/spidair.mjs" --warm >"$DEST/warm.txt" 2>&1
WARM_RC=$?
# headless smoke test: capture server only, no model call. The tool list must be read, bash, edit and write.
"${ENVC[@]}" timeout 300 node "$SNAP/bin/spidair.mjs" --profile "$PROFILE" --print-startup >"$DEST/print-startup.txt" 2>&1
SMOKE_RC=$?
if [ -f "$SNAP/lib/packages/allow.mjs" ]; then
  "${ENVC[@]}" node "$PN/scripts/loaded_packages.mjs" "$SNAP" "$PROFILE" >"$DEST/loaded-packages.json" 2>"$DEST/loaded-packages.err"
  LOAD_RC=$?
  HAS_PACKAGES=true
else
  echo '{"settings": {}, "packages": [], "note": "this commit has no package system (lib/packages absent)"}' >"$DEST/loaded-packages.json"
  LOAD_RC=0
  HAS_PACKAGES=false
fi
set -e
rm -rf "$SMOKE_HOME"
echo "warm (jiti cache): rc=$WARM_RC; $(tail -1 "$DEST/warm.txt" 2>/dev/null)"
echo "headless smoke (--print-startup, capture server, no model call): rc=$SMOKE_RC"
echo "packages under $PROFILE: rc=$LOAD_RC"
if [ "$WARM_RC" -ne 0 ] || [ "$SMOKE_RC" -ne 0 ] || [ "$LOAD_RC" -ne 0 ]; then
  echo "refusing: warm, smoke or package check failed (see $DEST/warm.txt, $DEST/print-startup.txt, $DEST/loaded-packages.err)" >&2
  exit 4
fi

python3 - "$DEST" "$HEAD_SHA" "$DEPS" "$SMOKE_RC" "$TRACKED" "$STATUS" "$ALLOW" "$PROFILE" "$ALLOWED_TOOLS" "$LABEL" "$TARGET" "$HAS_PACKAGES" <<'PY'
import datetime, json, re, sys
dest, head, deps, smoke_rc, tracked, status, allow, profile, allowed, label, target, has_packages = sys.argv[1:13]
allowed = set(allowed.split())
loaded = json.load(open(f"{dest}/loaded-packages.json"))
text = open(f"{dest}/print-startup.txt").read()
m = re.search(r"tool names: (.*)", text)
tools = [t.strip() for t in m.group(1).split(",")] if m else []
extra = [t for t in tools if t not in allowed and not t.startswith("__pi_deferred_placeholder__")]
if extra or not tools:
    print(f"refusing: headless profile sends unexpected tools {extra or '(none listed)'}", file=sys.stderr)
    sys.exit(5)
warm = open(f"{dest}/warm.txt").read().strip().splitlines()
out = {
    "yoc_harness_commit": head,
    "label": label,
    "requested_ref": target,
    "profile": profile,
    "tracked_files_dirty": bool(tracked),
    "allow_dirty_flag": allow == "--allow-dirty",
    "git_status_short": status.splitlines(),
    "deps": deps,
    "warm_last_line": warm[-1] if warm else "",
    "smoke_print_startup_rc": int(smoke_rc),
    "tools_sent": tools,
    "packages_loaded": loaded["packages"],
    "package_settings": loaded.get("settings", {}),
    "commit_has_package_system": has_packages == "true",
    "snapshot_made": datetime.datetime.now().isoformat(timespec="seconds"),
}
json.dump(out, open(f"{dest}/snapshot.json", "w"), indent=2)
print(f"snapshot ready: {label} commit {head[:12]}, profile {profile}, deps {deps}, tools {tools}, {len(loaded['packages'])} packages loaded")
PY
