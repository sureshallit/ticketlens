# TicketLens — AI Support Ticket Assistant on AWS EKS

TicketLens accepts a customer support ticket, has an LLM on **Amazon Bedrock** analyse it, and returns a
**category**, **priority**, **summary** and **suggested response**. Every ticket is stored in MySQL. It runs on
**Amazon EKS**, is built and deployed by **GitHub Actions**, and all AWS infrastructure is **Terraform**.

```bash
curl -s -X POST http://<load-balancer>/tickets -H "Content-Type: application/json" -d '{
  "subject": "Charged twice for my subscription",
  "description": "I was billed twice this month for the Pro plan. Please refund one of the charges.",
  "channel": "email"
}'
```
```json
{
  "ticket_id": "TKT-96C1B363",
  "status": "ANALYZED",
  "category": "Billing",
  "priority": "High",
  "summary": "Customer was charged twice for the Pro plan subscription and requests a refund for one charge.",
  "suggested_response": "We apologize for the billing issue you experienced. Our team will review your account ...",
  "model_id": "global.amazon.nova-2-lite-v1:0",
  "latency_ms": 879,
  "created_at": "2026-12-02T12:16:34"
}
```

---

## Architecture

```mermaid
flowchart LR
    user([Support agent / client])
    dev([Developer])

    subgraph gh[GitHub]
        repo[(Repository)]
        actions[GitHub Actions<br/>test → build → deploy]
    end

    subgraph aws[AWS account · ap-southeast-2]
        oidc[IAM OIDC provider<br/>+ deploy role]
        ecr[(Amazon ECR<br/>immutable tags, scan on push)]
        bedrock[Amazon Bedrock<br/>Nova 2 Lite · Converse API]
        cw[CloudWatch<br/>dashboard · alarms · EKS logs]
        sns[SNS alerts]

        subgraph vpc[VPC 10.40.0.0/16 · 2 AZs]
            subgraph pub[Public subnets]
                nlb[Network Load Balancer<br/>source-IP allow-list]
                nat[NAT gateway]
            end
            subgraph priv[Private subnets]
                subgraph eks[EKS 1.36 · 2 × t3.small nodes]
                    subgraph ns[namespace ticketlens]
                        api1[API pod]
                        api2[API pod]
                        mysql[(MySQL<br/>StatefulSet)]
                    end
                    lbc[AWS Load Balancer<br/>Controller]
                end
                ebs[(EBS gp3<br/>encrypted)]
            end
        end
    end

    user -->|HTTP| nlb --> api1 & api2
    api1 & api2 -->|SQL| mysql --- ebs
    api1 & api2 -->|Pod Identity role<br/>bedrock:InvokeModel| bedrock
    lbc -.->|creates| nlb
    priv -->|pull images, Bedrock| nat

    dev -->|git push| repo --> actions
    actions -->|OIDC token| oidc
    actions -->|docker push| ecr
    actions -->|kubectl apply -k| eks
    ecr -.->|image pull| eks
    bedrock --> cw
    nlb --> cw
    cw --> sns
```

### Request flow

1. A client sends `POST /tickets` to the **Network Load Balancer**. It admits only the allowed source IPs and
   sends traffic straight to the API pods' IPs.
2. The API validates the ticket and **saves it first** (`RECEIVED`), so a failed AI call never loses a ticket.
3. The API calls **Bedrock** through the Converse API with a system prompt that fixes the output to JSON with
   allowed values. Only the subject, channel and description are sent: the customer's email never reaches the model.
4. The reply is parsed and validated (category and priority must be allowed values), stored (`ANALYZED`) and
   returned. If Bedrock fails, the ticket is stored as `FAILED` and the API returns `502` with the ticket id.

### Design decisions

| Decision | Why |
|---|---|
| **FastAPI**, async, typed schemas (Pydantic) | Validation, OpenAPI docs and async I/O with little code |
| **Analyser and store behind interfaces** | `TICKETLENS_LLM_MODE=fake` runs everything with no AWS account (tests, CI, local); `bedrock` in the cloud. Same for in-memory vs MySQL |
| **Bedrock Converse API**, Amazon Nova 2 Lite, global inference profile | One API for every Bedrock model, so changing the model is a setting. Nova Lite is fast and cheap for classification |
| **Prompt hardening** | Ticket text is wrapped in `<ticket>` tags and treated as data (prompt injection), labels are fixed, no promises of refunds or dates, output is validated |
| **EKS Pod Identity** for AWS access | The API pod gets the `ticketlens-api` role with `bedrock:InvokeModel` on **one** model only. No access keys anywhere |
| **MySQL as a StatefulSet on EBS** | Simple and cheap for the assignment, and shows persistent storage on Kubernetes. Production: Amazon RDS Multi-AZ |
| **NLB with IP targets** via the AWS Load Balancer Controller | Layer-4, cheap, traffic goes straight to pods. An ALB with TLS (ACM) and WAF is the production step |
| **Private nodes, one NAT gateway** | Nodes have no public IPs. One NAT (not one per AZ) keeps the cost down; production would use one per AZ |
| **Immutable image tags = git commit** | A tag always means the same image; a rollback is redeploying an older commit |
| **Terraform modules** (`terraform-aws-modules/vpc`, `/eks`) | Well-tested building blocks; the repo holds only our choices |

---

## Repository layout

```
app/                      FastAPI application
  main.py                 routes: POST /tickets, GET /tickets/{id}, /healthz, /readyz, /docs
  llm.py                  Bedrock analyser (Converse API) + fake analyser, prompt, output parsing
  store.py                MySQL store (SQLAlchemy async) + in-memory store, start-up retry
  config.py               settings from TICKETLENS_* environment variables
tests/                    unit tests (no AWS, no database needed)
Dockerfile                multi-stage, non-root, health check
docker-compose.yml        local stack: API + MySQL
k8s/base/                 Deployment, Service, StatefulSet, PDB, NetworkPolicies, ServiceAccount
k8s/overlays/local/       Docker Desktop Kubernetes (fake analyser)
k8s/overlays/eks/         EKS: ECR image, gp3 volume, Network Load Balancer, Secret script
infra/terraform/          VPC, EKS, ECR, IAM (app, LB controller, EBS CSI, GitHub OIDC), monitoring
security/grype/           Grype scan of the deployed image, with analysis, and a script to re-run it
.github/workflows/        CI/CD pipeline (.github/actions/grype-scan: the image scan step)
```

---

## Run it locally

**Prerequisites:** Python 3.14, Docker.

### Tests and lint (no AWS, no database)

```bash
python -m venv .venv && source .venv/Scripts/activate      # Windows Git Bash; Linux/macOS: .venv/bin/activate
pip install -r requirements-dev.txt
ruff check .
pytest -q
```

### Full stack with Docker Compose (API + MySQL)

```bash
docker compose up --build -d
curl -s http://127.0.0.1:8000/readyz        # {"status":"ready","llm_mode":"fake","storage":"SqlStore"}
open http://127.0.0.1:8000/docs             # Swagger UI: try POST /tickets
```

This uses the **fake analyser** (keyword rules), so no AWS account is needed. To use Bedrock locally, sign in
to AWS and pass short-lived credentials:

```bash
eval "$(aws configure export-credentials --format env)"
TICKETLENS_LLM_MODE=bedrock docker compose up -d
```

---

## Deploy to AWS

**Prerequisites:** AWS CLI v2 signed in, Terraform ≥ 1.10, kubectl, Helm, and Bedrock model access to
Amazon Nova 2 Lite in `ap-southeast-2`.

### 1. Infrastructure (Terraform, ~20 minutes)

```bash
cd infra/terraform
cat > terraform.tfvars <<'EOF'
kubernetes_version  = "1.36"
admin_cidrs         = ["0.0.0.0/0"]   # GitHub-hosted runners need this; IAM sign-in is still required
node_instance_types = ["t3.small"]
# alarm_email       = "you@example.com"
EOF
terraform init
terraform plan -out all.tfplan
terraform apply all.tfplan
aws eks update-kubeconfig --region ap-southeast-2 --name ticketlens-eks --alias ticketlens-eks
```

Creates: VPC (2 AZs, public + private subnets, 1 NAT gateway), EKS 1.36 with a managed node group and add-ons
(VPC CNI with network policy enforcement, CoreDNS, kube-proxy, Pod Identity agent, EBS CSI driver,
metrics-server), ECR, IAM roles, GitHub OIDC trust, and the CloudWatch dashboard and alarms.

### 2. AWS Load Balancer Controller (once per cluster)

```bash
helm repo add eks https://aws.github.io/eks-charts && helm repo update eks
helm upgrade --install aws-load-balancer-controller eks/aws-load-balancer-controller \
  --kube-context ticketlens-eks -n kube-system \
  --set clusterName=ticketlens-eks --set region=ap-southeast-2 \
  --set vpcId=$(terraform output -raw vpc_id) \
  --set serviceAccount.name=aws-load-balancer-controller \
  --set replicaCount=2 --wait
```

Its AWS permissions come from the Pod Identity association Terraform created for
`kube-system/aws-load-balancer-controller`.

### 3. Database Secret (once per cluster)

```bash
bash k8s/overlays/eks/create-db-secret.sh
```

Generates random MySQL passwords inside the cluster. Nothing is written to disk, printed or committed.

### 4. Application

Push to `main` and the pipeline deploys it (below). By hand:

```bash
kubectl --context ticketlens-eks apply -k k8s/overlays/eks
kubectl --context ticketlens-eks -n ticketlens get svc ticketlens-api     # EXTERNAL-IP = the API's address
```

Before deploying, set `loadBalancerSourceRanges` in `k8s/overlays/eks/kustomization.yaml` to the addresses
that may use the API: every request calls Bedrock, which costs money.

---

## CI/CD (GitHub Actions)

[`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml)

| Trigger | Jobs |
|---|---|
| Pull request | **test**: ruff, pytest, render both Kustomize overlays, `terraform fmt` + `validate` → **build-image**: the Docker image builds and is scanned with **Grype** |
| Push to `main` | **test** → **deploy**: OIDC sign-in, build, push to ECR as `<commit>`, **Grype** scan and the ECR scan, `kubectl apply -k`, wait for the rollout, smoke test `/readyz` from inside a pod, **automatic `rollout undo`** if anything fails |

- **No AWS keys in GitHub.** The job requests a GitHub OIDC token; IAM role `ticketlens-github-deploy` trusts
  only `repo:sureshallit/ticketlens:ref:refs/heads/main`. That role can push to this one ECR repository and
  describe this one cluster; an EKS access entry lets it deploy.
- Deploys never overlap (`concurrency: deploy-dev`) and a rollout in progress is never cancelled.
- The `RollingUpdate` (`maxUnavailable: 0`), readiness probe and PodDisruptionBudget mean no downtime during a deploy.

---

## Security

| Area | What is in place |
|---|---|
| **Identity** | No long-lived keys. Pods: EKS Pod Identity. Pipeline: GitHub OIDC. People: short-lived `aws login` sessions |
| **Least privilege** | API role: `bedrock:InvokeModel` on one model. Deploy role: one ECR repo + one cluster. LB controller and EBS CSI: their own roles |
| **Network** | Nodes and pods in private subnets; NLB admits listed source IPs only; Kubernetes NetworkPolicies (enforced by the VPC CNI): default deny, API on 8000 only, MySQL only from API pods |
| **Cluster API** | IAM sign-in plus an EKS access entry required. Production: private endpoint, deploys from inside the VPC |
| **Secrets** | MySQL passwords generated in the cluster, never in git. Kubernetes Secrets encrypted with a KMS key. Production: AWS Secrets Manager + External Secrets Operator, or RDS-managed passwords |
| **Containers** | Non-root (UID 10001), read-only root file system, all Linux capabilities dropped, no privilege escalation, seccomp `RuntimeDefault`. Every image scanned with **Grype** in the pipeline (job summary, Security tab) and by ECR on push. Results and analysis of the deployed image: [`security/grype/`](security/grype/README.md) |
| **Data** | EBS volume and ECR encrypted at rest. The customer's email is never sent to the LLM |
| **LLM** | Prompt-injection guard (ticket text is data), output validated against fixed labels, input length capped |
| **Audit** | EKS control-plane `audit` and `authenticator` logs in CloudWatch (7 days) |

---

## Monitoring

| What | Where |
|---|---|
| **Dashboard** `ticketlens` | Bedrock calls, errors, throttles, p50/p90 latency, token counts; healthy and unhealthy API pods behind the load balancer (`terraform output dashboard_url`) |
| **Alarms → SNS** (`alarm_email`) | Bedrock server errors, client errors (IAM / model access), throttling, p90 latency > 10 s |
| **Health probes** | `/healthz` (liveness: process up), `/readyz` (readiness: database reachable). An unready pod gets no traffic |
| **Application logs** | One line per ticket and per Bedrock call (`ticket_id`, category, priority, tokens, latency): `kubectl logs -l app.kubernetes.io/name=ticketlens-api` |
| **Resources** | `kubectl top pods -n ticketlens` (metrics-server) |

Production additions: CloudWatch Container Insights or Prometheus/Grafana, logs shipped to CloudWatch Logs,
OpenTelemetry tracing, an alarm on the API's 5xx rate.

---

## Troubleshooting

| Symptom | Check |
|---|---|
| `/readyz` returns 503 | MySQL is down or starting: `kubectl -n ticketlens get pods`, `kubectl -n ticketlens logs mysql-0` |
| `POST /tickets` returns 502 | Bedrock failed; the ticket is saved as `FAILED` with the error. `kubectl logs` on the API; the dashboard's client and server errors. `AccessDeniedException` means the role or model access |
| API pods `Pending` | `kubectl describe pod`: usually no CPU, memory or pod slots on the nodes |
| Load balancer has no address | `kubectl -n kube-system logs deploy/aws-load-balancer-controller` |
| Load balancer times out | Your IP is not in `loadBalancerSourceRanges`, or no healthy targets (dashboard) |
| Pipeline: `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The run is not on `main` of this repository, or `id-token: write` is missing |
| Pipeline: `kubectl` times out | The EKS endpoint does not admit GitHub's addresses (`admin_cidrs`) |
| Node group stuck creating | On the AWS Free plan only free-tier instance types can launch (`t3.small` qualifies, `t3.medium` does not) |

---

## Cost

About **$0.25 per hour** while running (ap-southeast-2), roughly $6 per day:

| Item | $/hour |
|---|---|
| EKS control plane | 0.10 |
| NAT gateway | 0.059 |
| 2 × t3.small | 0.053 |
| Network Load Balancer | 0.025 |
| EBS, ECR, CloudWatch, Bedrock | cents |

Amazon Nova 2 Lite costs a fraction of a cent per ticket. The environment is created for testing and demos and
destroyed afterwards.

## Tear down

Delete the Kubernetes resources first: the load balancer and the EBS volume are created by Kubernetes, and
Terraform cannot delete the VPC while the load balancer exists.

```bash
kubectl --context ticketlens-eks delete namespace ticketlens --wait
helm uninstall aws-load-balancer-controller -n kube-system --kube-context ticketlens-eks
cd infra/terraform && terraform destroy
```

---

## What I would add for production

- **Amazon RDS for MySQL (Multi-AZ)** instead of the in-cluster StatefulSet, with Alembic migrations as a Kubernetes Job
- **ALB + ACM certificate (HTTPS) + AWS WAF**, a custom domain, and authentication (API keys or Cognito)
- **Private EKS endpoint** with deploys from inside the VPC; **Terraform remote state** in S3 with locking
- **Secrets Manager** with External Secrets Operator; **Karpenter** or Cluster Autoscaler and a Horizontal Pod Autoscaler
- **Asynchronous analysis** (SQS + worker) for high volumes, with retries, and Bedrock Guardrails
- **Argo CD** (GitOps) and separate dev and prod environments with approvals
