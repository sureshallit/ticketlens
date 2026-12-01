locals {
  # "global.amazon.nova-2-lite-v1:0" -> "amazon.nova-2-lite-v1:0"
  bedrock_foundation_model = replace(var.bedrock_model_id, "/^(global|us|eu|apac|au|jp)\\./", "")
}

data "aws_iam_policy_document" "bedrock_invoke" {
  statement {
    sid     = "InvokeOnlyTheConfiguredModel"
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = [
      # the inference profile the app calls...
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.bedrock_model_id}",
      # ...and the model itself, in whichever region the global profile routes to
      "arn:aws:bedrock:*::foundation-model/${local.bedrock_foundation_model}",
    ]
  }
}

resource "aws_iam_role" "api" {
  name               = "${var.project}-api"
  assume_role_policy = data.aws_iam_policy_document.pod_identity_trust.json
}

resource "aws_iam_role_policy" "api_bedrock" {
  name   = "bedrock-invoke"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.bedrock_invoke.json
}

# Pods using the ServiceAccount ticketlens/ticketlens-api get this role. No keys anywhere.
resource "aws_eks_pod_identity_association" "api" {
  cluster_name    = module.eks.cluster_name
  namespace       = "ticketlens"
  service_account = "ticketlens-api"
  role_arn        = aws_iam_role.api.arn
}
