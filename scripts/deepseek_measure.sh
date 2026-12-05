#!/bin/zsh
# Measure incident-swarm with a real model (DeepSeek): cost, wall time and human decisions.
#
#   zsh scripts/deepseek_measure.sh                 # steps 1-4 with the real model, small cost
#   zsh scripts/deepseek_measure.sh deepseek 1000   # smoke test + one incident on 1000 hosts
#   KIND=state_lag AUTONOMY=first zsh scripts/deepseek_measure.sh deepseek 1000
#   zsh scripts/deepseek_measure.sh scripted [N]    # the same steps offline, free (dry run)
#   zsh scripts/deepseek_measure.sh balance         # only print the DeepSeek balance, free
#   zsh scripts/deepseek_measure.sh live run --incidents 3 --seed 1 --llm deepseek  # the live swarm on the Fly lab
#   BENCH_TICKETS=40 BENCH_HOSTS=1000 BENCH_ONLY=1 zsh scripts/deepseek_measure.sh   # smoke + bench
#
# AUTONOMY (earned | first, default earned) applies to every step; KIND (default bad_config_deploy)
# is the fault of the large incident. BENCH_TICKETS and BENCH_HOSTS (default 10 and 300) size the
# bench; BENCH_ONLY=1 stops after it.
#
# Every ticket runs under a token and time budget: SMALL_CAPS for steps 1-4, and TOKENS_PER_HOST
# tokens per affected host for the large incident. A model that talks more than expected stops
# its ticket instead of draining the balance.
#
# The API key comes from the macOS Keychain entry that the deepseek-claude launcher uses (or from
# DEEPSEEK_API_KEY if it is already set). It lives only in this process: never printed, never
# written to disk. Results go to runs/<backend>-<UTC time>/.
set -euo pipefail

ROOT=${0:A:h:h}
PY="$ROOT/.venv/bin/python"
BACKEND=${1:-deepseek}
LARGE=${2:-0}  # affected hosts of the large incident; 0 runs steps 1-4 instead
TOKENS_PER_HOST=${TOKENS_PER_HOST:-10000}
AUTONOMY=${AUTONOMY:-earned}
KIND=${KIND:-bad_config_deploy}
BENCH_TICKETS=${BENCH_TICKETS:-10}
BENCH_HOSTS=${BENCH_HOSTS:-300}
BENCH_ONLY=${BENCH_ONLY:-0}
SMALL_CAPS=(--max-tokens 1000000 --max-seconds 600)  # per ticket; steps 1-4 need far less
LAUNCHER="$HOME/.local/bin/deepseek-claude"

load_key() {
  setopt local_options no_xtrace  # even under zsh -x, never trace the key
  [[ -n "${DEEPSEEK_API_KEY:-}" ]] && return 0
  local service=${DEEPSEEK_KEYCHAIN_SERVICE:-}
  if [[ -z "$service" && -r "$LAUNCHER" ]]; then
    service=$(sed -nE 's/^readonly KEYCHAIN_SERVICE="?([^"]*)"?$/\1/p' "$LAUNCHER")
  fi
  if [[ -z "$service" ]] || ! DEEPSEEK_API_KEY="$(security find-generic-password -a "$USER" -s "$service" -w 2>/dev/null)"; then
    print -u2 "No DeepSeek key found in the Keychain. Set DEEPSEEK_API_KEY (or DEEPSEEK_KEYCHAIN_SERVICE) and retry."
    exit 2
  fi
  export DEEPSEEK_API_KEY
}

# The account balance from the DeepSeek API, e.g. "USD 9.87", or "unknown (...)". Python reads the
# key from the environment, so it never appears on a command line or in the output.
balance() {
  "$PY" -I - <<'EOF'
import json
import os
import urllib.request

request = urllib.request.Request(
    "https://api.deepseek.com/user/balance",
    headers={"Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"], "Accept": "application/json"},
)
try:
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.load(response)
    infos = payload.get("balance_infos") or []
    print(", ".join(f"{item['currency']} {item['total_balance']}" for item in infos) or "unknown (empty)")
except Exception as exc:  # the balance is informative only; never stop the measurement for it
    print(f"unknown ({type(exc).__name__})")
EOF
}

# USD per 1M tokens for deepseek-flash at cache-miss prices; the reported cost is an upper bound
# because cache hits cost 50 times less. Peak hours cost double: 01:00-04:00 and 06:00-10:00 UTC,
# Monday to Friday (DeepSeek's pricing page; Chinese public holidays are off-peak, not handled).
pick_prices() {
  local hour=$((10#$(date -u +%H))) weekday=$(date -u +%u)
  if (( weekday <= 5 )) && (( (hour >= 1 && hour < 4) || (hour >= 6 && hour < 10) )); then
    PRICE_IN=0.30 PRICE_OUT=1.2 WINDOW="peak"
  else
    PRICE_IN=0.15 PRICE_OUT=0.6 WINDOW="off-peak"
  fi
}

# Fails fast when the API host cannot be resolved (a sleeping Mac or a dropped network), so a
# step does not burn through its tickets with failed calls.
check_network() {
  [[ "$BACKEND" == deepseek* ]] || return 0
  if ! "$PY" -I -c 'import socket; socket.getaddrinfo("api.deepseek.com", 443)' 2>/dev/null; then
    print -u2 "\nNo network: api.deepseek.com cannot be resolved. Results so far are in $OUT."
    exit 4
  fi
}

case "$BACKEND" in
  balance)
    load_key
    print "DeepSeek balance: $(balance)"
    exit 0
    ;;
  live)
    # The live swarm on the Fly lab (or --sim): every argument after "live" goes to
    # "python -m incident_swarm live", e.g. "live run --incidents 3 --seed 1 --llm deepseek".
    load_key
    shift
    if command -v caffeinate >/dev/null; then
      caffeinate -i -s -w $$ &!
    fi
    print "DeepSeek balance before: $(balance)"
    cd "$ROOT"
    "$PY" -m incident_swarm live "$@" && code=0 || code=$?  # set -e must not skip the balance below
    print "DeepSeek balance after: $(balance) (it can lag the spend by many minutes)"
    exit $code
    ;;
  deepseek*)
    load_key
    ;;
esac

if [[ ! "$LARGE" =~ '^[0-9]+$' ]]; then
  print -u2 "The second argument is the number of affected hosts of the large incident, got '$LARGE'."
  exit 2
fi
if [[ "$AUTONOMY" != earned && "$AUTONOMY" != first ]]; then
  print -u2 "AUTONOMY must be earned or first, got '$AUTONOMY'."
  exit 2
fi
if [[ ! "$TOKENS_PER_HOST" =~ '^[1-9][0-9]*$' ]]; then
  print -u2 "TOKENS_PER_HOST must be a positive whole number, got '$TOKENS_PER_HOST'."
  exit 2
fi
if [[ ! "$BENCH_TICKETS" =~ '^[1-9][0-9]*$' || ! "$BENCH_HOSTS" =~ '^[1-9][0-9]*$' ]]; then
  print -u2 "BENCH_TICKETS and BENCH_HOSTS must be positive whole numbers, got '$BENCH_TICKETS' and '$BENCH_HOSTS'."
  exit 2
fi
if [[ "$BENCH_ONLY" != 0 && "$BENCH_ONLY" != 1 ]]; then
  print -u2 "BENCH_ONLY must be 0 or 1, got '$BENCH_ONLY'."
  exit 2
fi
if [[ -e "$ROOT/STOP" ]]; then
  print -u2 "A STOP file (the kill switch) exists in $ROOT, so every ticket would stop at once."
  print -u2 "Delete it if it is left over from an earlier run, then run this script again."
  exit 2
fi
pick_prices

OUT="$ROOT/runs/$BACKEND-$(date -u +%Y%m%dT%H%M%SZ)"
# Keep the Mac awake while this script runs: a sleeping Mac drops the network mid-run.
if command -v caffeinate >/dev/null; then
  caffeinate -i -s -w $$ &!
fi
mkdir -p "$OUT"
COMMON=(--llm "$BACKEND" --price-in "$PRICE_IN" --price-out "$PRICE_OUT" --autonomy "$AUTONOMY")
cd "$ROOT"

print "backend=$BACKEND autonomy=$AUTONOMY prices in/out per 1M tokens: $PRICE_IN/$PRICE_OUT USD ($WINDOW)"
print "results: $OUT"
if [[ "$BACKEND" == deepseek* ]]; then
  BALANCE_BEFORE=$(balance)
  print "DeepSeek balance before: $BALANCE_BEFORE"
  # Printed on every exit, also when a step fails: the difference is the real spend.
  report_balance() {
    print "\nDeepSeek balance before: $BALANCE_BEFORE"
    print "DeepSeek balance after:  $(balance)   (the difference is the real spend; it can lag a few minutes)"
  }
  trap report_balance EXIT
fi

check_network
print "\n== 1/4 smoke test: one host, MTU mismatch, with the postmortem draft =="
"$PY" -m incident_swarm demo --kind mtu_mismatch --hosts 100 --llm "$BACKEND" --autonomy "$AUTONOMY" "${SMALL_CAPS[@]}" \
  --postmortem | tee "$OUT/demo.md"

# Stop before the paid steps if every model call of the smoke test failed (empty balance, bad key...).
# zsh matching only: grep may be replaced by a tool without back-references.
DEMO_REPORT=$(<"$OUT/demo.md")
if [[ "$DEMO_REPORT" =~ '([0-9]+) of ([0-9]+) scouts failed' ]] && [[ "${match[1]}" == "${match[2]}" ]]; then
  print -u2 "\nEvery model call in the smoke test failed, so nothing else was run."
  if [[ "$DEMO_REPORT" == *"HTTP 402"* ]]; then
    print -u2 "HTTP 402: the DeepSeek balance is empty. Top it up, then run this script again."
  elif [[ "$DEMO_REPORT" == *"HTTP 401"* ]]; then
    print -u2 "HTTP 401: the API key was rejected."
  fi
  exit 3
fi

if (( LARGE > 0 )); then
  # 8 regions: the affected hosts must fit into one region, so the fleet is 8x the incident.
  # At least 100k tokens: incidents of 1-3 hosts get three scouts per host.
  TOKEN_CAP=$(( LARGE * TOKENS_PER_HOST > 100000 ? LARGE * TOKENS_PER_HOST : 100000 ))
  check_network
  print "\n== one large incident: $KIND on $LARGE affected hosts, at most $TOKEN_CAP tokens =="
  "$PY" -m incident_swarm scale --sizes "$LARGE" --hosts $((LARGE * 8)) --parallelism 128 \
    --kind "$KIND" --max-tokens "$TOKEN_CAP" "${COMMON[@]}" | tee "$OUT/scale_${KIND}_$LARGE.md"
  print "Saved in $OUT. Check the llm_errors column: it should be 0."
  exit 0
fi

check_network
print "\n== 2/4 bench: $BENCH_TICKETS tickets on a $BENCH_HOSTS-host fleet =="
"$PY" -m incident_swarm bench --tickets "$BENCH_TICKETS" --hosts "$BENCH_HOSTS" --seed 7 --parallelism 32 \
  "${COMMON[@]}" "${SMALL_CAPS[@]}" --out "$OUT/bench" | tee "$OUT/bench.md"
warn_llm_errors() {
  local report=$(<"$OUT/bench.md")
  if [[ "$report" =~ '\| llm_errors \| ([0-9]+) \|' ]] && (( match[1] > 0 )); then
    print -u2 "\nWARNING: $match[1] model calls failed in the bench (llm_errors). Cost and time are"
    print -u2 "understated; check the llm_error events in $OUT/bench/audit.jsonl and rerun."
  fi
}
if [[ "$BENCH_ONLY" == 1 ]]; then
  print "\nSaved in $OUT"
  warn_llm_errors
  exit 0
fi

check_network
print "\n== 3/4 scale, scouts in parallel: 1, 10, 30 affected hosts =="
"$PY" -m incident_swarm scale --sizes 1,10,30 --hosts 1000 --parallelism 64 \
  "${COMMON[@]}" "${SMALL_CAPS[@]}" | tee "$OUT/scale_parallel.md"

check_network
print "\n== 4/4 scale, one scout at a time (baseline): 1, 10 affected hosts =="
"$PY" -m incident_swarm scale --sizes 1,10 --hosts 1000 --parallelism 1 \
  "${COMMON[@]}" "${SMALL_CAPS[@]}" | tee "$OUT/scale_sequential.md"

print "\nDone. Compare seconds in scale_parallel.md and scale_sequential.md; cost and human"
print "decisions are in bench.md. Saved in $OUT"

# Failed model calls end tickets early, which makes cost and time look better than they are.
warn_llm_errors
print "Check the llm_errors column of both scale tables too: it should be 0."
