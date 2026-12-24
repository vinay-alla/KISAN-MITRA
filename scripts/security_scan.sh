#!/usr/bin/env bash
# The scans behind docs/SECURITY.md. Needs `pip install pip-audit bandit` (development tools, not in requirements.txt).
# Exit status is non-zero if a dependency has a known vulnerability, bandit finds a HIGH issue, or a secret-looking string is committed.
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
status=0
echo "== known vulnerabilities in Python packages"
# One accepted finding, until Pillow releases a fix: CVE-2026-137940 (every version up to 13.0.0, the newest) needs ImageMath, which the app does not
# use. Remove the exception when `pip install -U Pillow` brings a fixed version. Every other finding still fails.
echo "accepted for now: CVE-2026-137940 in Pillow (no fix released; see docs/SECURITY.md)"
"$PY" -m pip_audit --ignore-vuln CVE-2026-137940 -r requirements.txt -r requirements-push.txt -r requirements-dev.txt || status=1
if git grep -nI --untracked "ImageMath" -- '*.py'; then
  echo "ImageMath is used, so CVE-2026-137940 can no longer be accepted"; status=1
fi
echo "== known vulnerabilities in npm packages"
npm audit || status=1
echo "== bandit (server, scripts, ml; tests and virtualenvs excluded): HIGH issues fail, MEDIUM are listed"
"$PY" -m bandit -r server scripts devserver.py ml -x server/tests,ml/tests,ml/.venv,.venv -q --severity-level high || status=1
"$PY" -m bandit -r server scripts devserver.py ml -x server/tests,ml/tests,ml/.venv,.venv -q --severity-level medium -f txt 2>/dev/null | grep -E "^>> Issue" | sort | uniq -c | sort -rn
echo "== secrets in tracked files"
if git grep -nIE "(AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|rzp_live_[A-Za-z0-9]{10,}|sk-ant-[A-Za-z0-9_-]{20,}|xox[bp]-[0-9A-Za-z-]{20,}|ghp_[A-Za-z0-9]{30,})" -- . ':!docs/SECURITY.md' ':!server/tests' ':!scripts/security_scan.sh'; then
  echo "a secret-looking string is committed"; status=1
else
  echo "none found"
fi
echo "== .env files in the repository"
if git ls-files | grep -E "(^|/)\.env($|\.)" | grep -v "\.env\.example$"; then status=1; else echo "none tracked"; fi
exit $status
