variable "project" {
  description = "Project name used by the foundation stack (project 1)."
  type        = string
  default     = "foundation"
}

variable "environment" {
  description = "Foundation environment to deploy into."
  type        = string
  default     = "dev"
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "github_repository" {
  description = "The one repository allowed to assume the roles, as owner/name."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repository))
    error_message = "github_repository must be exactly owner/name. Wildcards would let other repositories assume the roles."
  }
}

variable "github_branch" {
  description = "Branch allowed to push images."
  type        = string
  default     = "main"

  validation {
    condition     = !strcontains(var.github_branch, "*")
    error_message = "github_branch must name one branch, without wildcards."
  }
}

variable "github_environment" {
  description = "GitHub environment allowed to deploy."
  type        = string
  default     = "production"
}

variable "create_oidc_provider" {
  description = "An account can hold only one GitHub OIDC provider. Set false if it already has one."
  type        = bool
  default     = true
}
