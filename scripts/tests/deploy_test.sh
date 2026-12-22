#!/usr/bin/env bash
# Tests for scripts/deploy.sh. The aws and curl commands are replaced with
# fakes (scripts/tests/fakes), so the three outcomes can be exercised without
# an AWS account:
#
#   ok          new tasks healthy, new version served   -> deploy succeeds
#   unhealthy   new tasks never become healthy          -> ECS circuit breaker rolls back
#   wrong       tasks healthy, old version still served -> the script rolls back
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
DEPLOY="$HERE/../deploy.sh"
OLD="arn:aws:ecs:us-east-1:111122223333:task-definition/foundation-dev:7"
NEW="arn:aws:ecs:us-east-1:111122223333:task-definition/foundation-dev:8"

failures=0

run_scenario() { # run_scenario <name>; sets $status and $FAKE_STATE
  FAKE_STATE="$(mktemp -d)"
  export FAKE_STATE FAKE_SCENARIO="$1"
  echo "$OLD" >"$FAKE_STATE/current"
  echo "old-version" >"$FAKE_STATE/serving"
  : >"$FAKE_STATE/calls"
  PATH="$HERE/fakes:$PATH" \
    ECS_CLUSTER=foundation-dev ECS_SERVICE=foundation-dev \
    IMAGE="111122223333.dkr.ecr.us-east-1.amazonaws.com/foundation/app@sha256:abc" \
    VERSION=new-version APP_URL=http://app.test \
    SMOKE_RETRIES=2 SMOKE_DELAY=0 \
    "$DEPLOY" >"$FAKE_STATE/output" 2>&1
  status=$?
}

expect() { # expect "<description>" <command...>
  if "${@:2}"; then
    printf '  PASS  %s\n' "$1"
  else
    printf '  FAIL  %s\n' "$1"
    sed 's/^/        | /' "$FAKE_STATE/output"
    failures=$((failures + 1))
  fi
}

exit_is() { [ "$status" -eq "$1" ]; }
running_is() { [ "$(cat "$FAKE_STATE/current")" = "$1" ]; }
update_count_is() { [ "$(grep -c '^ecs update-service' "$FAKE_STATE/calls")" -eq "$1" ]; }
registered() { jq -e "$1" "$FAKE_STATE/registered.json" >/dev/null; }

echo "Scenario: healthy deploy"
run_scenario ok
expect "exits 0" exit_is 0
expect "service runs the new task definition" running_is "$NEW"
expect "service was updated exactly once" update_count_is 1
expect "new task definition uses the new image" registered '.containerDefinitions[0].image | endswith("@sha256:abc")'
expect "APP_VERSION is replaced, not duplicated" registered '[.containerDefinitions[0].environment[] | select(.name == "APP_VERSION")] == [{"name": "APP_VERSION", "value": "new-version"}]'
expect "other environment variables are kept" registered '.containerDefinitions[0].environment | any(.name == "DB_HOST")'
expect "roles and secrets are carried over unchanged" registered '.executionRoleArn != null and .taskRoleArn != null and (.containerDefinitions[0].secrets | length) == 1'
expect "read-only fields are stripped" registered 'has("taskDefinitionArn") or has("revision") or has("status") | not'

echo "Scenario: new tasks never become healthy"
run_scenario unhealthy
expect "exits non-zero" exit_is 1
expect "service is back on the previous task definition" running_is "$OLD"
expect "the script did not issue a second update (ECS rolled back)" update_count_is 1

echo "Scenario: healthy tasks, wrong version served"
run_scenario wrong
expect "exits non-zero" exit_is 1
expect "service is back on the previous task definition" running_is "$OLD"
expect "the script rolled back with a second update" update_count_is 2

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed."
  exit 1
fi
echo "All deploy script checks passed."
