#!/usr/bin/env bash
# Roll the ECS service to a new image, verify it, and roll back if it is wrong.
#
# Two independent safety nets:
#   1. ECS deployment circuit breaker: if the new tasks never become healthy,
#      ECS itself returns the service to the last working task definition.
#   2. Smoke test: if the tasks are healthy but the service is not serving the
#      new version correctly, this script redeploys the previous task definition.
#
# Required environment: ECS_CLUSTER, ECS_SERVICE, IMAGE (repo@sha256:...),
# VERSION, APP_URL. AWS credentials and region come from the environment.
set -euo pipefail

: "${ECS_CLUSTER:?}" "${ECS_SERVICE:?}" "${IMAGE:?}" "${VERSION:?}" "${APP_URL:?}"

HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

say() { printf '==> %s\n' "$*"; }

summary() { # also lands on the workflow run page when running in GitHub Actions
  say "$*"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then printf '%s\n\n' "$*" >>"$GITHUB_STEP_SUMMARY"; fi
}

service_json() {
  aws ecs describe-services --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE" --output json
}

roll_to() { # roll_to <task-definition-arn>
  aws ecs update-service --cluster "$ECS_CLUSTER" --service "$ECS_SERVICE" \
    --task-definition "$1" --output json >/dev/null
  aws ecs wait services-stable --cluster "$ECS_CLUSTER" --services "$ECS_SERVICE"
}

# --- 1. Remember what is running now -----------------------------------------

previous="$(service_json | jq -er '.services[0].taskDefinition')"
say "Currently running: $previous"

# --- 2. Register the same task definition with the new image -----------------
# Everything else (roles, CPU, secrets, log config) stays as the foundation
# defined it. Read-only fields are removed because the API rejects them on input.

aws ecs describe-task-definition --task-definition "$previous" --output json \
  | jq --arg image "$IMAGE" --arg version "$VERSION" '
      .taskDefinition
      | del(.taskDefinitionArn, .revision, .status, .requiresAttributes,
            .compatibilities, .registeredAt, .registeredBy, .deregisteredAt)
      | .containerDefinitions[0].image = $image
      | .containerDefinitions[0].environment |= (
          map(select(.name != "APP_VERSION")) + [{name: "APP_VERSION", value: $version}]
        )' >"$WORK/taskdef.json"

candidate="$(aws ecs register-task-definition --cli-input-json "file://$WORK/taskdef.json" \
  --output json | jq -er '.taskDefinition.taskDefinitionArn')"
say "Registered:        $candidate"

# --- 3. Roll out and let ECS judge task health -------------------------------

say "Rolling out $VERSION and waiting for the service to stabilise..."
roll_to "$candidate"

# The wait above also succeeds when the circuit breaker has rolled back, because
# the service is then stable on the OLD task definition. So check which one won.
running="$(service_json | jq -er '.services[0].deployments[] | select(.status == "PRIMARY") | .taskDefinition')"
if [ "$running" != "$candidate" ]; then
  summary "FAILED: new tasks did not become healthy. The ECS circuit breaker rolled back to \`${previous##*/}\`."
  exit 1
fi

# --- 4. Judge the service from the outside -----------------------------------

if "$HERE/smoke.sh" "$APP_URL" "$VERSION"; then
  summary "Deployed \`$VERSION\` as \`${candidate##*/}\` (previous: \`${previous##*/}\`)."
  exit 0
fi

summary "FAILED: smoke test did not pass on \`$VERSION\`. Rolling back to \`${previous##*/}\`."
roll_to "$previous"
summary "Rollback complete. The service is running \`${previous##*/}\` again."
exit 1
