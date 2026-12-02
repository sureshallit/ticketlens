variable "region" {
  description = "AWS region for everything (cluster, registry, Bedrock calls)."
  type        = string
  default     = "ap-southeast-2"
}

variable "project" {
  description = "Name used for resources and tags."
  type        = string
  default     = "ticketlens"
}

variable "kubernetes_version" {
  description = "EKS Kubernetes version. Use one in standard support: extended support costs 6x more per hour."
  type        = string
}

variable "admin_cidrs" {
  description = "IP ranges allowed to reach the EKS API endpoint. Your IP as x.x.x.x/32, or 0.0.0.0/0 for GitHub-hosted runners (IAM sign-in is still required)."
  type        = list(string)
}

variable "node_instance_types" {
  description = "EC2 instance types for the worker nodes."
  type        = list(string)
  default     = ["t3.small"]
}

variable "node_capacity_type" {
  description = "ON_DEMAND, or SPOT for ~60-70% cheaper nodes that AWS can reclaim."
  type        = string
  default     = "ON_DEMAND"
}

variable "node_desired_size" {
  type    = number
  default = 2
}

variable "github_repository" {
  description = "GitHub repository allowed to deploy through OIDC, as owner/name."
  type        = string
  default     = "sureshallit/ticketlens"
}

variable "github_owner_id" {
  description = "Numeric ID of the repository owner (gh api users/<owner> --jq .id)."
  type        = string
  default     = "288221381"
}

variable "github_repository_id" {
  description = "Numeric ID of the repository (gh api repos/<owner>/<name> --jq .id)."
  type        = string
  default     = "1479068704"
}

variable "bedrock_model_id" {
  description = "Bedrock inference profile the app calls."
  type        = string
  default     = "global.amazon.nova-2-lite-v1:0"
}

variable "alarm_email" {
  description = "Email address that receives CloudWatch alarms (confirm the subscription email). Empty: no email."
  type        = string
  default     = ""
}
