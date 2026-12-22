# Who may assume the pipeline's roles, and what each role may do.

mock_provider "aws" {
  source = "./tests/mocks"

  override_data {
    target = data.aws_iam_role.task_execution
    values = {
      arn = "arn:aws:iam::111122223333:role/foundation-dev-ecs-execution"
    }
  }

  override_data {
    target = data.aws_iam_role.task
    values = {
      arn = "arn:aws:iam::111122223333:role/foundation-dev-ecs-task"
    }
  }
}

variables {
  github_repository = "acme/shop"
}

run "build_role_trusts_one_branch_of_one_repository" {
  assert {
    condition = one([
      for c in data.aws_iam_policy_document.build_trust.statement[0].condition : c.values
      if endswith(c.variable, ":sub")
    ]) == tolist(["repo:acme/shop:ref:refs/heads/main"])
    error_message = "The build role's subject must be exactly repo:<owner>/<name>:ref:refs/heads/<branch>."
  }

  assert {
    condition = alltrue([
      for c in data.aws_iam_policy_document.build_trust.statement[0].condition : c.test == "StringEquals"
    ])
    error_message = "Use StringEquals in the trust policy. StringLike with a wildcard lets other branches or repositories in."
  }
}

run "deploy_role_trusts_only_the_github_environment" {
  assert {
    condition = one([
      for c in data.aws_iam_policy_document.deploy_trust.statement[0].condition : c.values
      if endswith(c.variable, ":sub")
    ]) == tolist(["repo:acme/shop:environment:production"])
    error_message = "The deploy role must be assumable only from the production environment, so its protection rules gate every deploy."
  }

  assert {
    condition = alltrue([
      for c in data.aws_iam_policy_document.deploy_trust.statement[0].condition : c.test == "StringEquals"
    ])
    error_message = "Use StringEquals in the trust policy."
  }
}

run "both_roles_check_the_token_audience" {
  assert {
    condition = alltrue([
      for doc in [data.aws_iam_policy_document.build_trust, data.aws_iam_policy_document.deploy_trust] :
      one([for c in doc.statement[0].condition : c.values if endswith(c.variable, ":aud")]) == tolist(["sts.amazonaws.com"])
    ])
    error_message = "Both trust policies must require the audience sts.amazonaws.com."
  }
}

run "build_role_can_only_push_to_its_repository" {
  assert {
    condition = alltrue([
      for s in data.aws_iam_policy_document.build.statement :
      s.resources == toset(["arn:aws:ecr:us-east-1:111122223333:repository/foundation/app"])
      if s.sid != "EcrLogin"
    ])
    error_message = "Image push permissions must be limited to the one ECR repository."
  }

  assert {
    condition = alltrue(flatten([
      for s in data.aws_iam_policy_document.build.statement : [for a in s.actions : startswith(a, "ecr:") && a != "ecr:*"]
    ]))
    error_message = "The build role needs specific ECR actions only: no wildcards, and nothing outside ECR."
  }
}

run "deploy_role_cannot_escalate_through_passrole" {
  assert {
    condition = one([
      for s in data.aws_iam_policy_document.deploy.statement : s.resources
      if contains(s.actions, "iam:PassRole")
      ]) == toset([
      "arn:aws:iam::111122223333:role/foundation-dev-ecs-execution",
      "arn:aws:iam::111122223333:role/foundation-dev-ecs-task",
    ])
    error_message = "iam:PassRole must name exactly the two existing task roles. With \"*\" the pipeline could run a task as any role in the account."
  }

  assert {
    condition = one([
      for s in data.aws_iam_policy_document.deploy.statement : one(s.condition).values
      if contains(s.actions, "iam:PassRole")
    ]) == tolist(["ecs-tasks.amazonaws.com"])
    error_message = "Restrict iam:PassRole with iam:PassedToService = ecs-tasks.amazonaws.com."
  }
}

run "deploy_role_can_update_only_the_one_service" {
  assert {
    condition = one([
      for s in data.aws_iam_policy_document.deploy.statement : s.resources
      if contains(s.actions, "ecs:UpdateService")
    ]) == toset(["arn:aws:ecs:us-east-1:111122223333:service/foundation-dev/foundation-dev"])
    error_message = "ecs:UpdateService must be limited to the one service."
  }

  assert {
    condition = alltrue(flatten([
      for s in data.aws_iam_policy_document.deploy.statement : [for a in s.actions : !startswith(a, "ecr:") && !endswith(a, "*")]
    ]))
    error_message = "The deploy role must not push images or use wildcard actions. Building and deploying are separate roles."
  }
}

run "wildcard_repository_is_rejected" {
  command = plan

  variables {
    github_repository = "acme/*"
  }

  expect_failures = [var.github_repository]
}
