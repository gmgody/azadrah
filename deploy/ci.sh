#!/usr/bin/env bash
# One gate for the whole project. Run this before any deploy.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "→ python syntax / lint"
python -m pyflakes app tests deploy

echo "→ javascript syntax"
node --check app/static/app.js
node --check app/static/owner.js

echo "→ tests"
python -m pytest -q

echo "→ terminal style checks"
python - <<'PY'
import pathlib, sys
bad = []
for path in pathlib.Path("deploy").glob("*.py"):
    text = path.read_text(encoding="utf-8")
    if "\t" in text:
        bad.append(f"{path}: tab character")
if bad:
    print("\n".join(bad)); sys.exit(1)
print("ok")
PY

echo
echo "gate passed — deploy with: python deploy/deploy_github.py --provider github --render"
