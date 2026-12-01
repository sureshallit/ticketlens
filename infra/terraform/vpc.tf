locals {
  azs = slice(data.aws_availability_zones.available.names, 0, 2)
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = ">= 6.0, < 7.0"

  name = "${var.project}-vpc"
  cidr = "10.40.0.0/16"
  azs  = local.azs

  # Private: worker nodes and pods (large, because each pod gets a VPC IP).
  private_subnets = ["10.40.0.0/19", "10.40.32.0/19"]
  # Public: only the load balancer and the NAT gateway.
  public_subnets = ["10.40.64.0/24", "10.40.65.0/24"]

  enable_nat_gateway   = true
  single_nat_gateway   = true # cost: one NAT for both zones (production: one per zone)
  enable_dns_hostnames = true
  enable_dns_support   = true

  # Tags the AWS Load Balancer Controller uses to find the right subnets.
  public_subnet_tags = {
    "kubernetes.io/role/elb" = "1"
  }
  private_subnet_tags = {
    "kubernetes.io/role/internal-elb" = "1"
  }
}
