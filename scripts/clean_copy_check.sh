#!/usr/bin/env bash
# Runs every suite from a fresh `git worktree` of one commit (tracked files only), reusing this machine's
# .venv, node_modules, PostgreSQL and Redis. Usage: scripts/clean_copy_check.sh [commit] > result.log
# It is the check "a step is done only when everything passes from a clean copy".
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
COMMIT="${1:-HEAD}"
W="${TMPDIR:-${TEMP:-/tmp}}/km-clean-$$"
git -C "$ROOT" worktree add --detach "$W" "$COMMIT" >/dev/null || exit 1
if [ -d "$ROOT/node_modules" ]; then
  if command -v powershell.exe >/dev/null 2>&1; then
    powershell.exe -NoProfile -Command "New-Item -ItemType Junction -Path '$(cygpath -w "$W")\\node_modules' -Target '$(cygpath -w "$ROOT")\\node_modules' | Out-Null"
  else
    ln -s "$ROOT/node_modules" "$W/node_modules"
  fi
fi
if [ -x "$ROOT/.venv/Scripts/python.exe" ]; then PY="$ROOT/.venv/Scripts/python"; export PATH="$ROOT/.venv/Scripts:$PATH"; else PY="$ROOT/.venv/bin/python"; export PATH="$ROOT/.venv/bin:$PATH"; fi
cd "$W" || exit 1
echo "commit: $(git rev-parse --short HEAD)"
echo "== server";    "$PY" -W ignore -m unittest discover -s server/tests -t . 2>&1 | grep -E "^(Ran|OK|FAILED|FAIL:|ERROR:)"
echo "== contract";  "$PY" tests/contract/run_local.py 2>&1 | grep -E "^(==|Ran|OK|FAILED|FAIL:|ERROR:)"
echo "== ml";        "$PY" -W ignore -m unittest discover -s ml/tests -t . 2>&1 | grep -E "^(Ran|OK|FAILED|FAIL:|ERROR:)"
echo "== node";      npm test 2>&1 | grep -E "^ℹ (tests|pass|fail)"
echo "== typecheck"; npm run typecheck 2>&1 | tail -2
echo "== playwright"; npx playwright test 2>&1 | tail -3
echo "== done"
cd "$ROOT" || exit 1
# Detach the node_modules link first: removing the worktree must never follow it into the real folder.
if command -v powershell.exe >/dev/null 2>&1; then
  powershell.exe -NoProfile -Command "\$j = '$(cygpath -w "$W")\\node_modules'; if (Test-Path \$j) { (Get-Item \$j).Delete() }"
else
  rm -f "$W/node_modules"
fi
git worktree remove --force "$W"
