# Monitoring without extra agents on the small nodes:
#   - Bedrock publishes its own metrics (calls, errors, throttles, latency, tokens).
#   - The Network Load Balancer publishes healthy/unhealthy targets and traffic.
#   - EKS control-plane audit and sign-in logs already go to CloudWatch (eks.tf).
# Alarms go to an SNS topic; set alarm_email to receive them.

resource "aws_sns_topic" "alerts" {
  name = "${var.project}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alarm_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alarm_email
}

locals {
  bedrock_alarms = {
    # Bedrock failing on its side: the API returns 502 and the ticket is saved as FAILED.
    server-errors = { metric = "InvocationServerErrors", stat = "Sum", threshold = 0, periods = 1,
    text = "Bedrock returned server errors" }
    # Our calls being rejected: a missing IAM permission or model access shows up here first.
    client-errors = { metric = "InvocationClientErrors", stat = "Sum", threshold = 0, periods = 1,
    text = "Bedrock rejected calls (IAM, model access or bad request)" }
    # We are over our Bedrock quota.
    throttles = { metric = "InvocationThrottles", stat = "Sum", threshold = 0, periods = 1,
    text = "Bedrock is throttling the API" }
    # The model is slow: 90% of calls should finish within 10 s.
    latency-p90 = { metric = "InvocationLatency", stat = "p90", threshold = 10000, periods = 3,
    text = "Bedrock p90 latency above 10 s for 15 minutes" }
  }
}

resource "aws_cloudwatch_metric_alarm" "bedrock" {
  for_each = local.bedrock_alarms

  alarm_name          = "${var.project}-bedrock-${each.key}"
  alarm_description   = each.value.text
  namespace           = "AWS/Bedrock"
  metric_name         = each.value.metric
  dimensions          = { ModelId = var.bedrock_model_id }
  extended_statistic  = startswith(each.value.stat, "p") ? each.value.stat : null
  statistic           = startswith(each.value.stat, "p") ? null : each.value.stat
  period              = 300
  evaluation_periods  = each.value.periods
  comparison_operator = "GreaterThanThreshold"
  threshold           = each.value.threshold
  treat_missing_data  = "notBreaching" # no calls is not a problem
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]
}

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = var.project
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6
        properties = {
          title  = "Bedrock calls and errors"
          region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            ["AWS/Bedrock", "Invocations", "ModelId", var.bedrock_model_id],
            [".", "InvocationClientErrors", ".", "."],
            [".", "InvocationServerErrors", ".", "."],
            [".", "InvocationThrottles", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6
        properties = {
          title  = "Bedrock latency (ms)"
          region = var.region, view = "timeSeries", period = 300
          metrics = [
            ["AWS/Bedrock", "InvocationLatency", "ModelId", var.bedrock_model_id, { stat = "p50", label = "p50" }],
            ["...", { stat = "p90", label = "p90" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 6, width = 12, height = 6
        properties = {
          title  = "Bedrock tokens (cost driver)"
          region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            ["AWS/Bedrock", "InputTokenCount", "ModelId", var.bedrock_model_id],
            [".", "OutputTokenCount", ".", "."],
          ]
        }
      },
      {
        # The load balancer is created by Kubernetes, not Terraform, so find it by search.
        type = "metric", x = 12, y = 6, width = 12, height = 6
        properties = {
          title  = "API pods behind the load balancer"
          region = var.region, view = "timeSeries", period = 60
          metrics = [
            [{ expression = "SEARCH('{AWS/NetworkELB,LoadBalancer,TargetGroup} MetricName=\"HealthyHostCount\" k8s-ticketle', 'Minimum', 60)", label = "healthy", id = "healthy" }],
            [{ expression = "SEARCH('{AWS/NetworkELB,LoadBalancer,TargetGroup} MetricName=\"UnHealthyHostCount\" k8s-ticketle', 'Maximum', 60)", label = "unhealthy", id = "unhealthy" }],
          ]
        }
      },
    ]
  })
}
