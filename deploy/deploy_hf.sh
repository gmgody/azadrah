#!/usr/bin/env bash
# Deploy AZADRAH to a Hugging Face Space (free, no card).
#
#   1) create the Space once: https://huggingface.co/new-space  → Docker → Blank
#   2) create a write token:   https://huggingface.co/settings/tokens
#   3) run:
#        HF_TOKEN=hf_xxx HF_SPACE=<username>/<space-name> bash deploy/deploy_hf.sh
#
# Optional: pass a Postgres URL so users, orders and codes survive rebuilds:
#        DATABASE_URL=postgresql://…:…@…neon.tech/azadrah?sslmode=require
set -euo pipefail
cd "$(dirname "$0")/.."
: "${HF_TOKEN:?HF_TOKEN is required}"
: "${HF_SPACE:?HF_SPACE=<user>/<space> is required}"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
echo "→ cloning the Space"
git clone --quiet "https://user:${HF_TOKEN}@huggingface.co/spaces/${HF_SPACE}" "$WORK/space" \
  || { echo "clone failed: create the Space first (Docker, Blank)"; exit 1; }

echo "→ copying the app"
rsync -a --delete \
  --exclude '.git' --exclude 'data' --exclude '__pycache__' --exclude 'tests' \
  --exclude 'docs/screens' --exclude '.env' \
  ./ "$WORK/space/"

# the Space's own README carries the SDK/port metadata
cp deploy/huggingface/README.md "$WORK/space/README.md"

if [[ -n "${DATABASE_URL:-}" ]]; then
  echo "→ DATABASE_URL detected"
fi

cd "$WORK/space"
git add -A
git -c user.email=deploy@azadrah -c user.name=Azadrah commit -qm "deploy azadrah $(date -u +%FT%TZ)" || true
git push --quiet origin HEAD

echo
echo "Space: https://huggingface.co/spaces/${HF_SPACE}"
echo "URL:   https://$(echo "$HF_SPACE" | tr '/' '-').hf.space"
cat <<'NOTE'

Now set the secrets (Space → Settings → Variables and secrets):
  AZD_OWNER_KEY   a long random string (this is your owner console key)
  AZD_SECRET_KEY  64 random characters
  DATABASE_URL    your Neon/Supabase Postgres URL (recommended)
  AZD_ENV         production
The container listens on 7860 because the Space README declares app_port: 7860.
NOTE
