#!/bin/sh
# Smoke test of an uploaded Worker version: one real translation through Gemini.
#   sh scripts/smoke_translate.sh https://<version>-hanzi-burst.<subdomain>.workers.dev
# deploy.yml runs it in PRs that change the Worker: a model or generationConfig that Gemini rejects
# (12-21: gemini-3.5-flash-lite answered 400 to thinkingBudget) then fails the PR instead of prod.
set -eu
base=${1:?usage: smoke_translate.sh BASE_URL}

# A fresh version can take a few seconds to answer. /api/config touches neither Gemini nor D1, so wait on it.
i=0
until curl -fsS -o /dev/null "$base/api/config"; do
  i=$((i + 1))
  [ "$i" -lt 12 ] || { echo "::error::$base/api/config does not answer"; exit 1; }
  sleep 5
done

# Exactly one translate call, no retries: each costs a Gemini request and counts against the daily limits,
# which live in the prod D1 that the version shares.
out=$(mktemp)
code=$(curl -sS -o "$out" -w '%{http_code}' -X POST "$base/api/translate" \
  -H 'Content-Type: application/json' --data '{"zh":"我想学汉字","lang":"ru"}') || code=000
body=$(cat "$out")
if [ "$code" = 200 ] && python3 -c '
import json, sys
t = json.load(open(sys.argv[1])).get("translation")
sys.exit(0 if isinstance(t, str) and t.strip() else 1)' "$out" 2>/dev/null; then
  echo "translate OK: $body"
  exit 0
fi
echo "::error::translate on $base answered HTTP $code: $body"
echo "502 llm_failed: Gemini refused the request (the reason is in 'wrangler tail'). 429: a daily limit in the shared D1, not a model failure."
exit 1
