# `make github` copies these into GitHub repository variables. None of them is
# a secret: knowing a role's ARN does not let anyone assume it.

output "build_role_arn" {
  value = aws_iam_role.build.arn
}

output "deploy_role_arn" {
  value = aws_iam_role.deploy.arn
}

output "ecr_repository_url" {
  value = data.aws_ecr_repository.app.repository_url
}

output "ecs_cluster" {
  value = local.name
}

output "ecs_service" {
  value = local.name
}

output "app_url" {
  value = "http://${data.aws_lb.app.dns_name}"
}
