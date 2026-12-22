#!/usr/bin/env bash
# The security gates. CI and `make scan` run this same script, so a gate that
# fails in the pipeline can be reproduced on a laptop with one command.
#
#   scripts/scan.sh source            secrets, vulnerable dependencies, IaC and Dockerfile misconfiguration
#   scripts/scan.sh image <image>     OS and library vulnerabilities in a built image
#   scripts/scan.sh sbom  <image>     write a CycloneDX SBOM to reports/sbom.cdx.json
#
# Each gate exits non-zero when it finds something, which stops the pipeline.
set -euo pipefail

# Scanner pinned by digest. The scanner runs with access to the source and the
# Docker socket, so it gets the same supply-chain care as anything else.
TRIVY_IMAGE="aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36" # 0.77.0

# Fail on HIGH and CRITICAL. Lower severities are reported by `make scan-report`.
SEVERITY="${SEVERITY:-HIGH,CRITICAL}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="${TRIVY_CACHE_DIR:-$HOME/.cache/trivy}"
mkdir -p "$CACHE" "$ROOT/reports"

trivy() {
  docker run --rm \
    -v "$ROOT":/src:ro \
    -v "$ROOT/reports":/reports \
    -v "$CACHE":/root/.cache/trivy \
    -v /var/run/docker.sock:/var/run/docker.sock:ro \
    -w /src \
    "$TRIVY_IMAGE" "$@"
}

case "${1:-}" in
  source)
    trivy fs \
      --scanners secret,vuln,misconfig \
      --severity "$SEVERITY" \
      --ignorefile /src/.trivyignore.yaml \
      --skip-dirs .terraform --skip-dirs .venv --skip-dirs reports \
      --exit-code 1 \
      .
    ;;
  image)
    : "${2:?usage: scan.sh image <image>}"
    # --ignore-unfixed: a finding with no released fix cannot be acted on, so
    # it must not block a deploy. It still appears in the SBOM-based report.
    trivy image \
      --scanners vuln \
      --severity "$SEVERITY" \
      --ignore-unfixed \
      --ignorefile /src/.trivyignore.yaml \
      --exit-code 1 \
      "$2"
    ;;
  sbom)
    : "${2:?usage: scan.sh sbom <image>}"
    trivy image --format cyclonedx --output /reports/sbom.cdx.json "$2"
    echo "Wrote reports/sbom.cdx.json"
    ;;
  *)
    sed -n '2,9p' "$0"
    exit 2
    ;;
esac
