SHELL := /bin/bash
.DEFAULT_GOAL := help

# Works with OpenTofu too: make up TF=tofu
TF      ?= terraform
ENV     ?= dev
REGION  ?= us-east-1
PROJECT ?= foundation
# The GitHub repository this checkout pushes to, as owner/name.
REPO    ?= $(shell gh repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null)

INFRA   = $(TF) -chdir=infra
TF_VARS = -var project=$(PROJECT) -var environment=$(ENV) -var region=$(REGION) -var github_repository=$(REPO)
PY      = .venv/bin
IMAGE   = app:local

GH_VARS = AWS_REGION AWS_BUILD_ROLE_ARN AWS_DEPLOY_ROLE_ARN ECR_REPOSITORY_URL ECS_CLUSTER ECS_SERVICE APP_URL

.PHONY: help up down plan init apply github github-clean verify test verify-infra scan build local fmt diagrams

help: ## Show this help
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-13s %s\n", $$1, $$2}'

up: init apply github ## Create the pipeline's AWS roles and connect this GitHub repository to them
	@echo "Done. Push to main (or run the workflow) to deploy."

down: github-clean ## Remove the roles and the GitHub configuration
	$(INFRA) destroy -input=false -auto-approve $(TF_VARS)

plan: init ## Show what `make up` would change in AWS
	$(INFRA) plan -input=false $(TF_VARS)

init:
	@test -n "$(REPO)" || { echo "Cannot detect the GitHub repository. Pass REPO=owner/name."; exit 1; }
	$(INFRA) init -input=false -reconfigure \
	  -backend-config="bucket=$(PROJECT)-tfstate-$$(aws sts get-caller-identity --query Account --output text)-$(REGION)" \
	  -backend-config="region=$(REGION)" \
	  -backend-config="key=$(PROJECT)/$(ENV)-cicd.tfstate"

apply:
	$(INFRA) apply -input=false -auto-approve $(TF_VARS)

github: ## Copy role ARNs and targets into GitHub variables; create the production environment
	@set -euo pipefail; \
	set_var() { gh variable set "$$1" --repo $(REPO) --body "$$2" >/dev/null && echo "  set $$1"; }; \
	set_var AWS_REGION          "$(REGION)"; \
	set_var AWS_BUILD_ROLE_ARN  "$$($(INFRA) output -raw build_role_arn)"; \
	set_var AWS_DEPLOY_ROLE_ARN "$$($(INFRA) output -raw deploy_role_arn)"; \
	set_var ECR_REPOSITORY_URL  "$$($(INFRA) output -raw ecr_repository_url)"; \
	set_var ECS_CLUSTER         "$$($(INFRA) output -raw ecs_cluster)"; \
	set_var ECS_SERVICE         "$$($(INFRA) output -raw ecs_service)"; \
	set_var APP_URL             "$$($(INFRA) output -raw app_url)"; \
	echo '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' \
	  | gh api --method PUT repos/$(REPO)/environments/production --input - >/dev/null; \
	gh api --method POST repos/$(REPO)/environments/production/deployment-branch-policies \
	  -f name=main -f type=branch >/dev/null 2>&1 || true; \
	echo "  environment 'production' deploys from main only"

github-clean:
	@for v in $(GH_VARS); do gh variable delete $$v --repo $(REPO) >/dev/null 2>&1 || true; done
	@gh api --method DELETE repos/$(REPO)/environments/production >/dev/null 2>&1 || true
	@echo "Removed GitHub variables and the production environment"

verify: test verify-infra scan ## Everything the pipeline checks before AWS: tests, IAM tests, both scans

$(PY)/pytest: app/requirements.txt app/requirements-dev.txt
	python3 -m venv .venv
	$(PY)/pip install --quiet -r app/requirements.txt -r app/requirements-dev.txt

test: $(PY)/pytest ## Lint, unit tests, rollback script tests and pipeline policy checks
	$(PY)/ruff check app
	$(PY)/ruff format --check app
	$(PY)/pytest -q
	scripts/tests/deploy_test.sh
	$(PY)/python scripts/tests/pipeline_policy_test.py

verify-infra: ## fmt, validate and test the pipeline's IAM against a mocked provider
	$(TF) fmt -check -recursive
	@$(INFRA) init -input=false -backend=false >/dev/null
	$(INFRA) validate
	$(INFRA) test

build:
	docker build --tag $(IMAGE) app

scan: build ## Run both security gates locally, exactly as the pipeline does
	scripts/scan.sh source
	scripts/scan.sh image $(IMAGE)

local: ## Run the app and a Postgres container locally on :8080
	docker compose -f app/compose.yaml up --build

fmt: ## Format Terraform and Python
	$(TF) fmt -recursive
	$(PY)/ruff format app

diagrams: ## Regenerate the diagrams in docs/diagrams
	python3 docs/diagrams/generate.py
