#!/usr/bin/env python3
"""Policy checks for the pipeline itself.

The workflow is security-critical code, so its rules are tested like code:
a change that unpins an action, widens token permissions or lets a job reach
AWS before the gates have passed fails here.

    python3 scripts/tests/pipeline_policy_test.py
"""

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/pipeline.yml"
SCAN = ROOT / "scripts/scan.sh"
DOCKERFILE = ROOT / "app/Dockerfile"

text = WORKFLOW.read_text()
workflow = yaml.safe_load(text)
jobs = workflow["jobs"]
triggers = workflow.get("on", workflow.get(True))  # YAML reads a bare `on` key as True
scan = SCAN.read_text()
dockerfile = DOCKERFILE.read_text()

AWS_JOBS = {"image", "deploy"}
GATES = {"test", "source-scan", "infra"}


def steps(job):
    return jobs[job].get("steps", [])


def all_steps():
    return [(name, step) for name in jobs for step in steps(name)]


def step_index(job, needle):
    """Position of the first step whose name, uses or run mentions `needle`."""
    for i, step in enumerate(steps(job)):
        if needle in f"{step.get('name', '')} {step.get('uses', '')} {step.get('run', '')}":
            return i
    return -1


def uses_refs():
    return [step["uses"] for _, step in all_steps() if "uses" in step]


CHECKS = []


def check(description, hint):
    def register(fn):
        CHECKS.append((description, hint, fn))
        return fn

    return register


# --- Identity ----------------------------------------------------------------

@check("no long-lived AWS keys are referenced",
       "Remove secrets.AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY and assume a role with role-to-assume (OIDC).")
def _():
    return not re.search(r"AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|aws-access-key-id|aws-secret-access-key", text)


@check("every AWS login assumes a role through OIDC",
       "Each aws-actions/configure-aws-credentials step needs `role-to-assume`.")
def _():
    logins = [s for _, s in all_steps() if "configure-aws-credentials" in s.get("uses", "")]
    return len(logins) >= 2 and all("role-to-assume" in s.get("with", {}) for s in logins)


@check("the workflow token is read-only by default",
       "Set top-level `permissions:` to `contents: read`. write-all hands every job a token that can change the repository.")
def _():
    return workflow.get("permissions") == {"contents": "read"}


@check("only the jobs that talk to AWS may request an OIDC token",
       "`id-token: write` belongs on the image and deploy jobs only, and no job should have other write permissions.")
def _():
    for name, job in jobs.items():
        perms = job.get("permissions", {})
        if not isinstance(perms, dict):
            return False
        writes = {k for k, v in perms.items() if v == "write"}
        if writes - {"id-token"} or (writes and name not in AWS_JOBS):
            return False
    return all(jobs[j].get("permissions", {}).get("id-token") == "write" for j in AWS_JOBS)


@check("deploys run in the production environment",
       "Give the deploy job `environment: production`. The deploy role trusts that environment and nothing else.")
def _():
    env = jobs["deploy"].get("environment")
    return (env.get("name") if isinstance(env, dict) else env) == "production"


# --- Gates -------------------------------------------------------------------

@check("the image job waits for every verification job",
       "The image job's `needs` must list test, source-scan and infra.")
def _():
    needs = jobs["image"].get("needs", [])
    return GATES <= set([needs] if isinstance(needs, str) else needs)


@check("credentials are requested only after the image scan",
       "In the image job, the image scan step must come before configure-aws-credentials.")
def _():
    scan_at = step_index("image", "scan.sh image")
    login_at = step_index("image", "configure-aws-credentials")
    return 0 <= scan_at < login_at


@check("no gate is allowed to fail quietly",
       "Remove `continue-on-error: true`. A gate that cannot stop the pipeline is a report, not a gate.")
def _():
    return not any(job.get("continue-on-error") for job in jobs.values()) and not any(
        step.get("continue-on-error") for _, step in all_steps())


@check("the scanner fails the build when it finds something",
       "scripts/scan.sh must pass `--exit-code 1` for both the source and the image scan.")
def _():
    return scan.count("--exit-code 1") >= 2 and "--exit-code 0" not in scan


@check("deploy only runs after the image job",
       "The deploy job must `needs: image`.")
def _():
    needs = jobs["deploy"].get("needs", [])
    return "image" in ([needs] if isinstance(needs, str) else needs)


# --- Supply chain ------------------------------------------------------------

@check("every action is pinned to a full commit SHA",
       "Replace tags such as @v4 with the 40-character commit SHA (keep the tag as a comment).")
def _():
    refs = uses_refs()
    return bool(refs) and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", ref) for ref in refs)


@check("the workflow cannot be triggered with elevated fork access",
       "Do not use pull_request_target: it runs untrusted pull request code with the base repository's permissions.")
def _():
    return "pull_request_target" not in (triggers if isinstance(triggers, (dict, list)) else [triggers])


@check("checkout does not leave the GitHub token on disk",
       "Every actions/checkout step needs `persist-credentials: false`.")
def _():
    checkouts = [s for _, s in all_steps() if s.get("uses", "").startswith("actions/checkout@")]
    return bool(checkouts) and all(s.get("with", {}).get("persist-credentials") is False for s in checkouts)


@check("the base image and the scanner are pinned by digest",
       "Every FROM line in app/Dockerfile and TRIVY_IMAGE in scripts/scan.sh need an @sha256: digest.")
def _():
    froms = re.findall(r"^FROM\s+(\S+)", dockerfile, flags=re.M)
    scanner = re.search(r'^TRIVY_IMAGE="([^"]+)"', scan, flags=re.M)
    return bool(froms) and all("@sha256:" in f for f in froms) and bool(scanner) and "@sha256:" in scanner.group(1)


@check("the container does not run as root",
       "app/Dockerfile must end up with a non-root USER.")
def _():
    users = re.findall(r"^USER\s+(\S+)", dockerfile, flags=re.M)
    return bool(users) and users[-1] not in ("root", "0")


def main():
    failures = 0
    print(f"Pipeline policy: {WORKFLOW.relative_to(ROOT)}")
    for description, hint, fn in CHECKS:
        try:
            passed = bool(fn())
        except Exception as exc:  # a malformed workflow is a failed check, not a crash
            passed, hint = False, f"{hint} ({type(exc).__name__}: {exc})"
        print(f"  {'PASS' if passed else 'FAIL'}  {description}")
        if not passed:
            print(f"        {hint}")
            failures += 1
    if failures:
        print(f"{failures} of {len(CHECKS)} policy checks failed.")
        return 1
    print(f"All {len(CHECKS)} policy checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
