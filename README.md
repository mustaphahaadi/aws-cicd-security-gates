# CI/CD with security gates

[![pipeline](https://github.com/mustaphahaadi/aws-cicd-security-gates/actions/workflows/pipeline.yml/badge.svg)](https://github.com/mustaphahaadi/aws-cicd-security-gates/actions/workflows/pipeline.yml)

A GitHub Actions pipeline that takes a container from commit to a running ECS
service on AWS. It holds no AWS keys, stops at the first failed security gate,
and takes a bad release back out by itself.

```
make verify   # every gate, on your machine, no AWS account
make up       # create the pipeline's AWS roles and connect this repository
make down     # remove them
```

It deploys the sample app onto the stack from
[aws-multi-az-foundation](https://github.com/mustaphahaadi/aws-multi-az-foundation)
(project 1), which must be running for the deploy stage.

## The pipeline

![Pipeline: verify, build and gate the image, then publish and deploy across a credential boundary](docs/diagrams/pipeline.png)

| Stage | Runs on | What stops the pipeline |
|---|---|---|
| Lint and unit tests | every push and pull request | a `ruff` finding (including bandit security rules), a failing test, a broken rollback script, a pipeline policy violation |
| Source scan | every push and pull request | a committed secret, a vulnerable dependency, a Dockerfile or Terraform misconfiguration |
| Pipeline IAM tests | every push and pull request | a trust policy or permission wider than intended |
| Image scan | every push and pull request | a HIGH or CRITICAL vulnerability with a released fix |
| Publish | `main` only | nothing new: it pushes the exact image that passed |
| Deploy | `main` only, `production` environment | unhealthy tasks or a failed smoke test, both followed by rollback |

Pull requests run everything left of the credential boundary and stop. No job
there can reach AWS, because the roles only trust `main` and the `production`
environment.

## No stored credentials

![Keyless authentication: each job presents an OIDC token and receives one-hour credentials for one narrowly scoped role](docs/diagrams/oidc.png)

There is no AWS access key in this repository or its settings. Each job asks
GitHub for a signed OIDC token, and AWS exchanges it for one-hour credentials
only if the token's subject matches the role's trust policy exactly.

| Role | Who can assume it | What it can do |
|---|---|---|
| `foundation-dev-gha-build` | this repository, `main` branch | push images to one ECR repository |
| `foundation-dev-gha-deploy` | this repository, `production` environment | update one ECS service; pass only the two existing task roles |

`infra/tests/identity.tftest.hcl` asserts all of this against a mocked
provider, so a change that widens either role fails CI before it reaches AWS.

## Automatic rollback

![Deploy and rollback: ECS judges task health, the pipeline judges the service, and either failure returns to the previous version](docs/diagrams/rollback.png)

`scripts/deploy.sh` has two independent safety nets. If the new tasks never
become healthy, the ECS deployment circuit breaker returns the service to the
last working task definition. If the tasks are healthy but the smoke test
fails, the script redeploys the previous task definition itself. Either way
users stay on the old version and the run is marked failed with the reason.

Both paths are tested without AWS. `scripts/tests/deploy_test.sh` runs the
script against a fake AWS CLI through three scenarios:

```
Scenario: healthy deploy                          -> succeeds, one update
Scenario: new tasks never become healthy          -> fails, ECS rolled back
Scenario: healthy tasks, wrong version served     -> fails, script rolled back
```

## The pipeline is tested too

The workflow is security-critical code, so its rules are checked like code.
`scripts/tests/pipeline_policy_test.py` fails the build if a change unpins an
action, widens the token's permissions, references a stored AWS key, lets a
gate fail quietly, or moves the credential step ahead of the image scan.
Fifteen checks, run on every push.

## What the gates caught while building this

The first image built for this project failed its own gate with five HIGH
findings, all in `pip` and `setuptools` from the base image. Neither is needed
to run the app, so the Dockerfile became a two-stage build whose runtime stage
has no package manager at all. The gate then passed with zero findings. That
is the intended loop: the gate fails, the fix removes the cause instead of
adding an exception, and `.trivyignore.yaml` stays empty.

## Prerequisites

- For `make verify`: Docker, Python 3.13, Terraform >= 1.10 (or OpenTofu,
  `TF=tofu`), GNU Make, `jq`
- For `make up`: also AWS credentials in your shell, the GitHub CLI signed in
  with admin access to this repository, and project 1 running in the same
  account and region

## Usage

| Command | What it does |
|---|---|
| `make verify` | Lint, unit tests, rollback script tests, pipeline policy checks, IAM tests, source scan, image scan |
| `make test` | Lint and tests only |
| `make scan` | Both security gates, exactly as the pipeline runs them |
| `make up` | Create the OIDC provider and two roles, set the GitHub repository variables, create the `production` environment limited to `main` |
| `make plan` | Show what `make up` would change in AWS |
| `make down` | Remove the GitHub configuration and destroy the roles |
| `make local` | Run the app with a local Postgres on `localhost:8080` |

After `make up`, push to `main` or run the workflow from the Actions tab. Until
then the pipeline still runs every gate and simply skips publish and deploy, so
the badge is meaningful before any AWS setup.

If the account already has a GitHub OIDC provider, apply with
`-var create_oidc_provider=false`; an account can hold only one.

To require a human approval before each deploy, add required reviewers to the
`production` environment in the repository settings. The deploy role already
trusts only that environment, so the approval cannot be bypassed from another
job or branch.

## Cost estimate

This project adds almost nothing to the AWS bill.

| Item | Cost |
|---|---|
| IAM roles and OIDC provider | free |
| GitHub Actions on a public repository | free |
| ECR storage, about 60 MB per image, 10 kept | under $0.10 per month |
| The stack it deploys to (project 1, `dev`) | about $0.13 per hour while it runs |

Run `make down` in project 1 when you are finished; that is where the hourly
cost is.

## Decisions and trade-offs

**OIDC instead of access keys.** A long-lived key in GitHub secrets can leak
through a log, a compromised action or a careless fork setting, and then works
from anywhere until someone rotates it. An OIDC token is minted per job,
expires in minutes, and is only useful for a role whose trust policy names this
repository.

**Two roles instead of one.** Building and deploying are different levels of
risk. The build role can be assumed by any job on `main` but can only push an
image. The deploy role can change production but can only be assumed from the
`production` environment, where GitHub enforces the branch rule and any
reviewers.

**Role ARNs are repository variables, not secrets.** An ARN is an identifier,
not a credential: knowing it does not let anyone assume the role. Keeping it
out of secrets means it is visible in logs when debugging, and it makes the
point that the trust policy is the control.

**One scanner, run from a script.** Trivy covers secrets, dependencies, IaC and
the image, so there is one tool to pin and understand. The gates live in
`scripts/scan.sh` and the workflow only calls it, so `make scan` reproduces a
CI failure locally with the same scanner version.

**Actions pinned to commit SHAs, images to digests.** A tag such as `v4` can be
moved to different code after it was reviewed. Dependabot proposes the updates
so the pins do not rot.

**The image gate ignores vulnerabilities without a fix.** A finding nobody can
act on would block every deploy and teach people to bypass the gate. Unfixed
findings still appear in the SBOM attached to each run.

**Deploy by digest.** The task definition references `repo@sha256:...`, so what
runs is byte-for-byte what was scanned, even if a tag were somehow reused.

**A deploy script instead of a marketplace action.** Sixty lines of shell that
can be read, run locally and tested against a fake AWS CLI. The rollback logic
is the most important code in the pipeline, so it should not be a dependency.

**Rolling update, not blue/green.** ECS rolling deployment with 100% minimum
healthy keeps full capacity during a release and needs no second target group
or CodeDeploy. The cost is a short window where old and new tasks both serve
traffic. Blue/green is project 4.

**Terraform owns the infrastructure, the pipeline owns the release.** After the
pipeline has deployed, running `make apply` in project 1 would set the service
back to the image Terraform last built. In a long-lived setup the foundation's
ECS service would ignore changes to its task definition; here project 1 stays
runnable on its own, and the trade-off is written down.

**Not included:** image signing and provenance attestation, DAST against the
running service, deploy approvals (one setting away, see Usage), and multiple
environments.

## Security notes

- No AWS credentials are stored in the repository, in GitHub secrets or in the
  workflow. `make up` is the only step that uses your own credentials.
- The workflow's default permission is `contents: read`. Only the two jobs that
  talk to AWS request `id-token: write`.
- `actions/checkout` runs with `persist-credentials: false`, so the GitHub
  token is not left in the workspace for later steps.
- The deploy role cannot grant a task more access than project 1 already
  defined: `iam:PassRole` is limited to the two existing task roles and to ECS.
- The image runs as a non-root user on a read-only filesystem, has no package
  manager, and is tested that way in CI before it is published.
- ECR tags are immutable and each image is tagged with its commit SHA.

## Use it as a lab

[aws-cicd-security-gates-lab](https://github.com/mustaphahaadi/aws-cicd-security-gates-lab)
is the teaching version of this repository: the same pipeline with ten
deliberate security flaws, from stored access keys to a scanner that cannot
fail. Learners fix them until `make verify` passes, and a `solution` branch
holds the answers, one task per commit.

## Layout

```
app/                The sample app, its tests and a two-stage Dockerfile
infra/              OIDC provider and the two IAM roles, with tests
scripts/
  scan.sh           The security gates (used by CI and by make scan)
  deploy.sh         Roll out, verify, roll back
  smoke.sh          Post-deploy check through the load balancer
  tests/            deploy.sh tests with a fake aws and curl; pipeline policy checks
.github/workflows/  pipeline.yml
docs/               Walkthrough script; diagrams and their generator
```
