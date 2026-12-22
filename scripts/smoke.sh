#!/usr/bin/env bash
# Post-deploy check from the outside, through the load balancer.
#
#   scripts/smoke.sh <base-url> <expected-version>
#
# Passes only when the service is alive, can reach its database, and is
# serving the version that was just deployed.
set -uo pipefail

url="${1:?usage: smoke.sh <base-url> <expected-version>}"
expected="${2:?usage: smoke.sh <base-url> <expected-version>}"
retries="${SMOKE_RETRIES:-12}"
delay="${SMOKE_DELAY:-5}"

check() {
  local served
  curl -fsS --max-time 10 "$url/healthz" >/dev/null || { echo "  /healthz did not answer 200"; return 1; }
  curl -fsS --max-time 10 "$url/readyz" >/dev/null || { echo "  /readyz did not answer 200 (database unreachable?)"; return 1; }
  served="$(curl -fsS --max-time 10 "$url/" | jq -r '.version')" || { echo "  / did not answer"; return 1; }
  [ "$served" = "$expected" ] || { echo "  serving version '$served', expected '$expected'"; return 1; }
}

for attempt in $(seq 1 "$retries"); do
  echo "Smoke test, attempt $attempt of $retries"
  if check; then
    echo "Smoke test passed: $url is serving $expected"
    exit 0
  fi
  [ "$attempt" -lt "$retries" ] && sleep "$delay"
done

echo "Smoke test failed after $retries attempts"
exit 1
