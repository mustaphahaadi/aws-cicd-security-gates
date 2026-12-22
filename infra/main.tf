# The pipeline's identity in AWS. No access keys exist anywhere: GitHub Actions
# presents a short-lived OIDC token, and AWS exchanges it for temporary
# credentials only if the token's claims match a role's trust policy.
#
# Two roles, because building and deploying are different jobs:
#   build  - may push images to one ECR repository. Assumable from the main branch.
#   deploy - may roll one ECS service. Assumable only from the "production"
#            GitHub environment, which is where approvals and branch rules live.

data "aws_caller_identity" "current" {}
data "aws_partition" "current" {}

locals {
  name       = "${var.project}-${var.environment}" # matches project 1's naming
  account_id = data.aws_caller_identity.current.account_id
  arn_prefix = "arn:${data.aws_partition.current.partition}"

  oidc_host = "token.actions.githubusercontent.com"
  oidc_arn  = var.create_oidc_provider ? aws_iam_openid_connect_provider.github[0].arn : data.aws_iam_openid_connect_provider.github[0].arn

  ecs_service_arn = "${local.arn_prefix}:ecs:${var.region}:${local.account_id}:service/${local.name}/${local.name}"
}

# --- What project 1 created --------------------------------------------------
# Looked up, not hard-coded, so `plan` fails clearly if the foundation is not up.

data "aws_ecr_repository" "app" {
  name = "${var.project}/app"
}

data "aws_iam_role" "task_execution" {
  name = "${local.name}-ecs-execution"
}

data "aws_iam_role" "task" {
  name = "${local.name}-ecs-task"
}

data "aws_lb" "app" {
  name = local.name
}

# --- GitHub as an identity provider ------------------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 1 : 0

  url            = "https://${local.oidc_host}"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_openid_connect_provider" "github" {
  count = var.create_oidc_provider ? 0 : 1

  url = "https://${local.oidc_host}"
}

# --- Build role --------------------------------------------------------------

data "aws_iam_policy_document" "build_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.oidc_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = ["sts.amazonaws.com"]
    }

    # StringEquals on the full subject: this repository, this branch, nothing
    # else. A pull request or another branch gets a different subject.
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:sub"
      values   = ["repo:${var.github_repository}:ref:refs/heads/${var.github_branch}"]
    }
  }
}

data "aws_iam_policy_document" "build" {
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # this action does not support resource-level permissions
  }

  statement {
    sid = "PushToOneRepository"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart",
    ]
    resources = [data.aws_ecr_repository.app.arn]
  }
}

resource "aws_iam_role" "build" {
  name                 = "${local.name}-gha-build"
  description          = "GitHub Actions: push images for ${var.github_repository}"
  assume_role_policy   = data.aws_iam_policy_document.build_trust.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "build" {
  name   = "push-image"
  role   = aws_iam_role.build.id
  policy = data.aws_iam_policy_document.build.json
}

# --- Deploy role -------------------------------------------------------------

data "aws_iam_policy_document" "deploy_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [local.oidc_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:aud"
      values   = ["sts.amazonaws.com"]
    }

    # A job only gets this subject by running in the named GitHub environment,
    # so the environment's branch rule and reviewers gate every deploy.
    condition {
      test     = "StringEquals"
      variable = "${local.oidc_host}:sub"
      values   = ["repo:${var.github_repository}:environment:${var.github_environment}"]
    }
  }
}

data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "RollOneService"
    actions   = ["ecs:DescribeServices", "ecs:UpdateService"]
    resources = [local.ecs_service_arn]
  }

  statement {
    sid       = "TaskDefinitions"
    actions   = ["ecs:DescribeTaskDefinition", "ecs:RegisterTaskDefinition"]
    resources = ["*"] # neither action supports resource-level permissions
  }

  # The real limit on RegisterTaskDefinition: a task can only be given these
  # two roles, and only ECS may receive them. The pipeline cannot hand a task
  # more access than the foundation already granted.
  statement {
    sid       = "PassOnlyTheExistingTaskRoles"
    actions   = ["iam:PassRole"]
    resources = [data.aws_iam_role.task_execution.arn, data.aws_iam_role.task.arn]

    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "${local.name}-gha-deploy"
  description          = "GitHub Actions: deploy ${var.github_repository} to ${local.name}"
  assume_role_policy   = data.aws_iam_policy_document.deploy_trust.json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "deploy" {
  name   = "roll-service"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}
