#!/usr/bin/env bash
set -euo pipefail

base=${GGSKILLS_SMOKE_URL:-http://localhost:5173}
timeout=${GGSKILLS_SMOKE_TIMEOUT_S:-600}
jar=$(mktemp)
trap 'rm -f "$jar"' EXIT

request() {
  curl --silent --show-error --fail-with-body --max-time 15 --cookie "$jar" --cookie-jar "$jar" "$@"
}

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

request -X POST "$base/auth/dev-login" -H 'Content-Type: application/json' \
  -d "{\"login\":\"smoke-$(date +%s)-$$\"}" >/dev/null
request -X POST "$base/api/me/consent" >/dev/null

skills=$(request "$base/api/skills?limit=1")
skill_id=$(jq -r '.[0].id // empty' <<<"$skills")
[[ -n $skill_id ]] || fail "No listed skill. Import and approve a skill before running the smoke test."
payload=$(jq -nc --arg skill "$skill_id" '{
  skill_id: $skill, harness: "claude-code", model: "Haiku 5.5",
  task: "Write a one-line haiku about bicycles to haiku.txt"
}')
created=$(request -H 'Content-Type: application/json' -d "$payload" "$base/api/battles")
battle_id=$(jq -er '.id' <<<"$created")
url="$base/api/battles/$battle_id"
deadline=$((SECONDS + timeout))
while :; do
  battle=$(request "$url")
  status=$(jq -er '.status' <<<"$battle")
  if [[ $status != queued && $status != running ]]; then
    break
  fi
  (( SECONDS < deadline )) || fail "Timed out waiting for battle $battle_id ($status)."
  sleep 2
done

if [[ $status != ready ]]; then
  reason=$(jq -r '.failure_reason // "unknown"' <<<"$battle")
  fail "Battle $battle_id ended $status ($reason). Check the worker and gateway logs."
fi
jq -e '
  any(.events[]; .side == "a" and .kind == "text") and
  any(.events[]; .side == "b" and .kind == "text") and
  any((.files.a + .files.b)[]; . == "haiku.txt")
' <<<"$battle" >/dev/null || fail "Battle $battle_id did not produce both answers and haiku.txt."

vote=$(request -H 'Content-Type: application/json' -d '{"choice":"a"}' "$url/vote")
jq -e '.reveal.skill_side == "a" or .reveal.skill_side == "b"' <<<"$vote" >/dev/null
printf 'smoke ok (%s)\n' "$battle_id"
