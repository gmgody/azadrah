#!/usr/bin/env bash
# آزادراه monitor: site, API, database, inventory engine, AI, error rate, disk.
# exit 0 = green, 1 = failure (systemd timer / cron friendly). One JSON line per run.
set -uo pipefail
BASE="${AZD_BASE:-http://127.0.0.1:8000}"
LOG="${AZD_MONITOR_LOG:-$(cd "$(dirname "$0")/.." && pwd)/data/monitoring.log}"
WEBHOOK="${AZD_ALERT_WEBHOOK:-}"
fail=0; msgs=()

check() { if [[ "$2" != "0" ]]; then fail=1; msgs+=("$1: $3"); fi
  printf '  %-20s %s\n' "$1" "$([[ "$2" == "0" ]] && echo OK || echo "FAIL — $3")"; }

PORTAL="${AZD_PORTAL:-https://azadrah.deed.page/}"
portal=$(curl -fsS --max-time 15 "$PORTAL" 2>/dev/null); rc=$?
check permanent-portal "$rc" "permanent portal unreachable"
[[ "$portal" == *"6037991928521081"* ]] && check portal-content 0 "" || check portal-content 1 "portal body unexpected"

mirrors=$(curl -fsS --max-time 10 "$BASE/api/mirrors" 2>/dev/null)
live=$(printf '%s' "$mirrors" | python -c "
import json,sys
try: print(len(json.load(sys.stdin).get('mirrors') or []))
except Exception: print(0)" 2>/dev/null)
[[ "${live:-0}" -ge 1 ]] && check mirrors-live 0 "" || check mirrors-live 1 "no public mirror advertised"
for mirror in $(printf '%s' "$mirrors" | python -c "
import json,sys
try: [print(u) for u in json.load(sys.stdin).get('mirrors') or []]
except Exception: pass" 2>/dev/null); do
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "$mirror/api/health")
  [[ "$code" == "200" ]] && check "mirror:${mirror#https://}" 0 "" \
    || check "mirror:${mirror#https://}" 1 "HTTP $code"
done

html=$(curl -fsS --max-time 10 "$BASE/" 2>/dev/null); rc=$?
check website "$rc" "root unreachable"
[[ "$html" == *"آزادراه"* ]] && check website-content 0 "" || check website-content 1 "shell marker missing"

health=$(curl -fsS --max-time 10 "$BASE/api/health" 2>/dev/null); rc=$?
check api "$rc" "health unreachable"
status=$(printf '%s' "$health" | python -c "import json,sys;print(json.load(sys.stdin)['status'])" 2>/dev/null)
db=$(printf '%s' "$health" | python -c "import json,sys;print(json.load(sys.stdin)['database'])" 2>/dev/null)
[[ "$status" == "ok" ]] && check backend 0 "" || check backend 1 "status=${status:-?}"
[[ "$db" == "up" ]] && check database 0 "" || check database 1 "database=${db:-?}"

cycle=$(printf '%s' "$health" | python -c "import json,sys;print(json.load(sys.stdin)['engine']['last_cycle_at'] or '')" 2>/dev/null)
[[ -n "$cycle" ]] && check inventory-engine 0 "" || check inventory-engine 1 "no discovery cycle yet"
avail=$(printf '%s' "$health" | python -c "import json,sys;print(json.load(sys.stdin)['inventory']['available'])" 2>/dev/null)
if [[ "${avail:-0}" -gt 0 ]]; then check stock 0 ""
else printf '  %-20s %s\n' stock "WARN — 0 configs sellable (no authorised source connected)"; fi

ai=$(printf '%s' "$health" | python -c "import json,sys;print(json.load(sys.stdin)['ai']['configured'])" 2>/dev/null)
if [[ "${ai:-0}" -gt 0 ]]; then check ai-providers 0 ""
elif [[ "${AZD_REQUIRE_AI:-0}" == "1" ]]; then check ai-providers 1 "no provider configured"
else printf '  %-20s %s\n' ai-providers "WARN — none configured (chat returns 503)"; fi

rss=$(ps -o rss= -p "$(pgrep -f 'uvicorn app.main:app' | head -1)" 2>/dev/null | tr -d ' ')
[[ -n "$rss" ]] && check memory "$(awk -v m="$rss" 'BEGIN{print (m<900000)?0:1}')" "rss=${rss}KB"
disk=$(df -P "$(dirname "$LOG")" | awk 'NR==2{gsub("%","",$5);print $5}')
[[ -n "$disk" ]] && check disk "$(awk -v d="$disk" 'BEGIN{print (d<90)?0:1}')" "disk ${disk}%"

summary=$(IFS='; '; echo "${msgs[*]:-all checks passed}")
python - "$LOG" "$BASE" "$fail" "$summary" <<'PY'
import json, sys, datetime
log, base, fail, summary = sys.argv[1:5]
with open(log, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                         "base": base, "ok": fail == "0", "detail": summary}, ensure_ascii=False) + "\n")
print(f"\n{'PASS' if fail == '0' else 'FAIL'} -> {summary}")
PY
if [[ "$fail" != "0" && -n "$WEBHOOK" ]]; then
  curl -fsS --max-time 10 -H 'content-type: application/json' \
    -d "{\"text\":\"Azadrah monitor FAILED at $BASE: $summary\"}" "$WEBHOOK" >/dev/null 2>&1 || true
fi
exit "$fail"
