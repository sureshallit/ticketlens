module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = ">= 21.0, < 22.0"

  name               = "${var.project}-eks"
  kubernetes_version = var.kubernetes_version

  # API endpoint: public, limited to admin_cidrs, and every caller must still sign in with
  # IAM and have an EKS access entry. GitHub-hosted runners use changing addresses, so the
  # CI/CD pipeline needs admin_cidrs = ["0.0.0.0/0"]; in production the endpoint would be
  # private and the deploy would run inside the VPC (self-hosted runner or CodeBuild).
  endpoint_public_access       = true
  endpoint_private_access      = true
  endpoint_public_access_cidrs = var.admin_cidrs

  # Whoever runs terraform apply becomes cluster admin (your AWS sign-in).
  enable_cluster_creator_admin_permissions = true

  # Pods get AWS permissions through EKS Pod Identity, so no IRSA OIDC provider is needed.
  enable_irsa = false

  kms_key_deletion_window_in_days = 7 # shortest wait before AWS deletes the key after destroy

  # Control-plane logs to CloudWatch: who did what (audit) and who signed in (authenticator).
  # Kept 7 days to keep the cost down.
  enabled_log_types                      = ["audit", "authenticator"]
  cloudwatch_log_group_retention_in_days = 7

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.private_subnets

  addons = {
    vpc-cni = {
      before_compute = true
      # Turns on NetworkPolicy enforcement, so our default-deny policies actually apply.
      configuration_values = jsonencode({ enableNetworkPolicy = "true" })
    }
    eks-pod-identity-agent = {
      before_compute = true
    }
    coredns    = {}
    kube-proxy = {}
    # Resource usage for kubectl top (and a Horizontal Pod Autoscaler later).
    # One replica: the t3.small nodes have few pod slots.
    metrics-server = {
      configuration_values = jsonencode({ replicas = 1 })
    }
    aws-ebs-csi-driver = {
      # Lets MySQL's PersistentVolumeClaim create an EBS volume.
      pod_identity_association = [{
        role_arn        = aws_iam_role.ebs_csi.arn
        service_account = "ebs-csi-controller-sa"
      }]
    }
  }

  eks_managed_node_groups = {
    general = {
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = var.node_instance_types
      capacity_type  = var.node_capacity_type
      min_size       = 1
      max_size       = 3
      desired_size   = var.node_desired_size
      labels = {
        workload = "general"
      }
    }
  }
}

# Trust policy shared by every role a pod uses through EKS Pod Identity.
data "aws_iam_policy_document" "pod_identity_trust" {
  statement {
    actions = ["sts:AssumeRole", "sts:TagSession"]
    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }
  }
}

# EBS CSI driver: creates and attaches EBS volumes for PersistentVolumeClaims.
resource "aws_iam_role" "ebs_csi" {
  name               = "${var.project}-ebs-csi"
  assume_role_policy = data.aws_iam_policy_document.pod_identity_trust.json
}

resource "aws_iam_role_policy_attachment" "ebs_csi" {
  role       = aws_iam_role.ebs_csi.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEBSCSIDriverPolicy"
}

# AWS Load Balancer Controller: turns our Ingress into an Application Load Balancer.
module "aws_lb_controller_pod_identity" {
  source  = "terraform-aws-modules/eks-pod-identity/aws"
  version = ">= 2.11, < 3.0"

  name                            = "${var.project}-aws-lbc"
  attach_aws_lb_controller_policy = true

  associations = {
    this = {
      cluster_name    = module.eks.cluster_name
      namespace       = "kube-system"
      service_account = "aws-load-balancer-controller"
    }
  }
}
