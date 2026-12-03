# TicketLens — AI Support Ticket Assistant on AWS EKS

TicketLens accepts a customer support ticket, has an LLM on **Amazon Bedrock** analyse it, and returns a
**category**, **priority**, **summary** and **suggested response**. Tickets are stored in MySQL. The app is
Python/FastAPI in a Docker image, runs on **Amazon EKS**, is built and deployed by **GitHub Actions**, and all
AWS infrastructure is **Terraform**.

```bash
curl -s -X POST http://<api-address>/tickets -H "Content-Type: application/json" -d '{
  "subject": "Charged twice for my subscription",
  "description": "I was billed twice this month for the Pro plan. Please refund one of the charges.",
  "channel": "email"
}'
```
```json
{
  "ticket_id": "TKT-96C1B363",
  "status": "ANALYZED",
  "subject": "Charged twice for my subscription",
  "channel": "email",
  "category": "Billing",
  "priority": "High",
  "summary": "Customer was charged twice for the Pro plan subscription and requests a refund for one charge.",
  "suggested_response": "We apologize for the billing issue you experienced. Our team will review your account and process a refund for the duplicate charge. ...",
  "model_id": "global.amazon.nova-2-lite-v1:0",
  "latency_ms": 879,
  "created_at": "2026-12-02T12:16:34"
}
```

> **Status.** The AWS environment was created, tested end to end (Bedrock analysis, MySQL on an EBS volume,
> deployment by the pipeline) and then destroyed to avoid cost. It can be recreated in about 25 minutes for a
> live demo ([Deploy to AWS](#deploy-to-aws-eks)). Everything in [Run it locally](#run-it-locally) works
> without an AWS account.

---

## Contents

- [Quick start: pick a way to run it](#quick-start-pick-a-way-to-run-it)
- [Architecture](#architecture)
- [API](#api)
- [Configuration](#configuration)
- [Repository layout](#repository-layout)
- [Run it locally](#run-it-locally): Python · Docker · Docker Compose · Kubernetes with and without a database
- [Deploy to AWS (EKS)](#deploy-to-aws-eks)
- [CI/CD (GitHub Actions)](#cicd-github-actions)
- [Security](#security) · [Monitoring](#monitoring) · [Troubleshooting](#troubleshooting) · [Cost](#cost) · [Tear down](#tear-down)
- [What I would add for production](#what-i-would-add-for-production)

---

## Quick start: pick a way to run it

Every option below was tested on Windows 11 with Docker Desktop. Commands are for **bash** (Linux, macOS, or
Git Bash on Windows). Without AWS credentials the app uses a **fake analyser** (keyword rules), so it runs
anywhere; switching to Bedrock is one setting.

| Option | Needs | Database | Tickets survive a restart? | Section |
|---|---|---|---|---|
| **A.** Python, no Docker | Python 3.14 | none (in memory) | No | [A](#a-python-only-no-docker-no-database) |
| **B.** One Docker container | Docker | none (in memory, **no volume**) | No | [B](#b-docker-one-container-no-database-no-volume) |
| **C.** Docker Compose | Docker | MySQL 8.4, named Docker volume | **Yes** | [C](#c-docker-compose-api--mysql-with-a-persistent-volume) |
| **D.** Kubernetes with MySQL | Docker Desktop Kubernetes (or kind / minikube) | MySQL StatefulSet, **PersistentVolumeClaim** | **Yes** | [D](#d-kubernetes-api--mysql-with-a-persistent-volume) |
| **E.** Kubernetes without a database | Same as D | none (in memory, **no PersistentVolume**) | No | [E](#e-kubernetes-api-only-no-database-no-persistent-volume) |
| **F.** AWS EKS | AWS account, Terraform, kubectl, Helm | MySQL StatefulSet on an encrypted EBS gp3 volume | **Yes** | [Deploy to AWS](#deploy-to-aws-eks) |

The quickest look is **B**: one `docker build`, one `docker run`, then open http://127.0.0.1:8000/docs.

---

## Architecture

```mermaid
flowchart LR
    user([Support agent / client])
    dev([Developer])

    subgraph gh[GitHub]
        repo[(Repository)]
        actions[GitHub Actions<br/>test → build → scan → deploy]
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
2. The API validates the ticket (FastAPI + Pydantic; invalid input gets `422`) and **saves it first**
   (`RECEIVED`), so a failed AI call never loses a ticket.
3. The API calls **Bedrock** through the Converse API with a system prompt that fixes the output to JSON with
   allowed values. Only the subject, channel and description are sent: the customer's email never reaches the model.
4. The reply is parsed and validated (category and priority must be allowed values), stored (`ANALYZED`) and
   returned. If Bedrock fails, the ticket is stored as `FAILED` and the API returns `502` with the ticket id.

### Design decisions

| Decision | Why |
|---|---|
| **FastAPI**, async, typed schemas (Pydantic) | Validation, OpenAPI docs and async I/O with little code |
| **Analyser and store behind interfaces** | `TICKETLENS_LLM_MODE=fake` runs everything with no AWS account (tests, CI, local); `bedrock` in the cloud. Likewise in-memory storage when no database is configured, MySQL when one is |
| **Bedrock Converse API**, Amazon Nova 2 Lite, global inference profile | One API for every Bedrock model, so changing the model is a setting. Nova Lite is fast and cheap for classification |
| **Prompt hardening** | Ticket text is wrapped in `<ticket>` tags and treated as data (prompt injection), labels are fixed, no promises of refunds or dates, output is validated |
| **EKS Pod Identity** for AWS access | The API pod gets the `ticketlens-api` role with `bedrock:InvokeModel` on **one** model only. No access keys anywhere |
| **MySQL as a StatefulSet on EBS** | Simple and cheap for the assignment, and shows persistent storage on Kubernetes. Production: Amazon RDS Multi-AZ |
| **Start-up retry for the database** | The API waits up to 90 s for MySQL instead of crashing, so pods start cleanly in any order (0 restarts) |
| **NLB with IP targets** via the AWS Load Balancer Controller | Layer 4, cheap, traffic goes straight to pods. An ALB with TLS (ACM) and WAF is the production step |
| **Private nodes, one NAT gateway** | Nodes have no public IPs. One NAT (not one per AZ) keeps the cost down; production would use one per AZ |
| **Immutable image tags = git commit** | A tag always means the same image; a rollback is redeploying an older commit |
| **Kustomize base + overlays** | One set of manifests; each environment (local, local without a database, EKS) changes only what differs |
| **Terraform modules** (`terraform-aws-modules/vpc`, `/eks`) | Well-tested building blocks; the repo holds only our choices |

---

## API

Interactive documentation (Swagger UI) is at **`/docs`**; opening `/` redirects there. `/docs` is switched off when
`TICKETLENS_APP_ENV=prod`.

| Method and path | Purpose | Responses |
|---|---|---|
| `POST /tickets` | Submit and analyse a ticket | `201` analysed ticket · `422` invalid input · `502` analysis failed (the ticket is saved as `FAILED`; the message contains its id) |
| `GET /tickets/{ticket_id}` | Read a stored ticket | `200` · `404` |
| `GET /healthz` | Liveness: the process is up (never checks the database) | `200` |
| `GET /readyz` | Readiness: storage is reachable; also shows the LLM mode and storage type | `200` · `503` |

**Request body** of `POST /tickets`:

| Field | Required | Rules |
|---|---|---|
| `subject` | yes | 3–200 characters |
| `description` | yes | 10–20,000 characters (only the first 6,000 are sent to the model) |
| `channel` | no | `web` (default), `email`, `chat` or `phone` |
| `customer_email` | no | a valid email address; stored, never sent to the model |

**Analysis values:** `category` is one of `Billing`, `Technical`, `Account`, `Bug`, `Feature Request`, `General`;
`priority` is one of `Low`, `Medium`, `High`, `Urgent`. `status` is `RECEIVED`, `ANALYZED` or `FAILED`.

---

## Configuration

All settings are environment variables (12-factor). On Kubernetes they come from a ConfigMap
(`k8s/base/kustomization.yaml`) and, for the database URL, a Secret.

| Variable | Default | Meaning |
|---|---|---|
| `TICKETLENS_APP_ENV` | `local` | `local`, `dev` or `prod`; `prod` hides `/docs` |
| `TICKETLENS_LOG_LEVEL` | `INFO` | Log level |
| `TICKETLENS_LLM_MODE` | `fake` | `fake` (keyword rules, no AWS) or `bedrock` |
| `TICKETLENS_AWS_REGION` | `ap-southeast-2` | Region for Bedrock |
| `TICKETLENS_BEDROCK_MODEL_ID` | none | Required with `bedrock`, e.g. `global.amazon.nova-2-lite-v1:0` |
| `TICKETLENS_BEDROCK_TIMEOUT_SECONDS` | `30` | Timeout of one Bedrock call |
| `TICKETLENS_BEDROCK_MAX_TOKENS` | `800` | Maximum length of the model's reply |
| `TICKETLENS_MAX_TICKET_CHARS` | `6000` | Longer descriptions are cut before they reach the model |
| `TICKETLENS_DATABASE_URL` | none | MySQL URL, e.g. `mysql+asyncmy://user:pass@host:3306/ticketlens?charset=utf8mb4`. **Not set = tickets kept in memory** |
| `TICKETLENS_DB_STARTUP_TIMEOUT_SECONDS` | `90` | How long the API waits for the database at start-up |

AWS credentials are never settings: the standard AWS credential chain is used (your sign-in locally, the pod's
IAM role on EKS).

---

## Repository layout

```
app/                        FastAPI application
  main.py                   routes: POST /tickets, GET /tickets/{id}, /healthz, /readyz, / -> /docs
  llm.py                    Bedrock analyser (Converse API) + fake analyser, prompt, output parsing
  store.py                  MySQL store (SQLAlchemy async) + in-memory store, start-up retry
  schemas.py                request/response shapes and allowed values (Pydantic)
  models.py                 the tickets table (SQLAlchemy)
  config.py                 settings from TICKETLENS_* environment variables
tests/                      unit tests (no AWS, no database needed)
Dockerfile                  multi-stage, non-root, health check
docker-compose.yml          local stack: API + MySQL with a named volume
k8s/base/                   Deployment, Service, MySQL StatefulSet, PDB, NetworkPolicies, ServiceAccount
k8s/overlays/local/         local Kubernetes: API + MySQL on a PersistentVolumeClaim (fake analyser)
k8s/overlays/local-nodb/    local Kubernetes: API only, tickets in memory, no database, no PersistentVolume
k8s/overlays/eks/           EKS: ECR image, Bedrock, gp3 volume, Network Load Balancer, Secret script
infra/terraform/            VPC, EKS, ECR, IAM (app, LB controller, EBS CSI, GitHub OIDC), monitoring
security/grype/             Grype scan of the deployed image, with analysis, and a script to re-run it
.github/workflows/          CI/CD pipeline (.github/actions/grype-scan: the image scan step)
```

---

## Run it locally

Get the code first:

```bash
git clone https://github.com/sureshallit/ticketlens.git
cd ticketlens
```

Every option ends the same way: open **http://127.0.0.1:8000/docs** (or the port given) in a browser, choose
**POST /tickets → Try it out → Execute**, then read the ticket back with **GET /tickets/{ticket_id}**. Or with curl:

```bash
B=http://127.0.0.1:8000                     # the address of the option you started
curl -s $B/readyz                           # shows llm_mode and storage (MemoryStore or SqlStore)
curl -s -X POST $B/tickets -H "Content-Type: application/json" \
  -d '{"subject":"Cannot log in after password reset","description":"Every login attempt says invalid credentials since I reset my password.","channel":"web"}'
curl -s $B/tickets/TKT-XXXXXXXX             # the ticket_id from the response
```

### A. Python only (no Docker, no database)

Needs **Python 3.14**. Tickets are kept in memory and lost when the process stops.

```bash
python -m venv .venv
source .venv/bin/activate                   # Windows Git Bash: source .venv/Scripts/activate
pip install -r requirements-dev.txt
ruff check . && pytest -q                   # lint + 14 unit tests, no AWS or database needed
uvicorn app.main:app --port 8000            # Ctrl+C to stop
```

`/readyz` shows `"storage":"MemoryStore"`.

### B. Docker: one container (no database, no volume)

No database URL is set, so the app keeps tickets **in the container's memory**. Nothing is written to disk and
there is **no volume**: removing or restarting the container loses every ticket.

```bash
docker build -t ticketlens-api:local .
docker run --rm -d --name ticketlens -p 8000:8000 ticketlens-api:local
curl -s http://127.0.0.1:8000/readyz        # {"status":"ready","llm_mode":"fake","storage":"MemoryStore"}
docker logs ticketlens                      # one log line per analysed ticket
docker stop ticketlens
```

### C. Docker Compose: API + MySQL (with a persistent volume)

MySQL 8.4 keeps its data in the named Docker volume **`ticketlens_mysql-data`**. The API waits for MySQL to be
healthy before it starts.

```bash
docker compose up --build -d
curl -s http://127.0.0.1:8000/readyz        # {"status":"ready","llm_mode":"fake","storage":"SqlStore"}
```

See the data in MySQL, and that it survives a restart:

```bash
docker compose exec mysql sh -c 'mysql -uticketlens -p"$MYSQL_PASSWORD" ticketlens -e "SELECT id, status, category, priority, created_at FROM tickets;"'
docker compose restart api                  # the tickets are still there afterwards
docker compose down                         # stops everything, KEEPS the volume (data stays)
docker compose down -v                      # stops everything and DELETES the volume
```

**With Bedrock instead of the fake analyser** (needs an AWS account with access to Amazon Nova 2 Lite in
`ap-southeast-2`). Short-lived credentials from your AWS sign-in are passed in; nothing is stored:

```bash
aws sts get-caller-identity                 # check you are signed in
eval "$(aws configure export-credentials --format env)"
TICKETLENS_LLM_MODE=bedrock docker compose up -d
curl -s http://127.0.0.1:8000/readyz        # "llm_mode":"bedrock"
```

### D. Kubernetes: API + MySQL (with a persistent volume)

Uses **Docker Desktop's built-in Kubernetes** (Settings → Kubernetes → Enable). The overlay `k8s/overlays/local`
runs one API pod and the MySQL **StatefulSet**, whose data lives on a **PersistentVolumeClaim** (`data-mysql-0`,
2 GiB, the cluster's default StorageClass). MySQL passwords are throwaway local values in the overlay.

```bash
docker build -t ticketlens-api:local .      # Docker Desktop's Kubernetes uses local images directly
kubectl config use-context docker-desktop
kubectl apply -k k8s/overlays/local
kubectl -n ticketlens rollout status statefulset/mysql --timeout=300s
kubectl -n ticketlens rollout status deployment/ticketlens-api --timeout=300s
kubectl -n ticketlens get pods,pvc          # mysql-0 and the API Running; data-mysql-0 Bound
kubectl -n ticketlens port-forward svc/ticketlens-api 8080:80
```

Then open **http://127.0.0.1:8080/docs** (the port-forward runs until Ctrl+C).

Show that the data is on the persistent volume and survives the database pod being replaced:

```bash
kubectl -n ticketlens exec mysql-0 -- sh -c 'mysql -uticketlens -p"$MYSQL_PASSWORD" ticketlens -e "SELECT id, status, category FROM tickets;"'
kubectl -n ticketlens delete pod mysql-0    # Kubernetes creates a new mysql-0 on the same volume
kubectl -n ticketlens rollout status statefulset/mysql
kubectl -n ticketlens exec mysql-0 -- sh -c 'mysql -uticketlens -p"$MYSQL_PASSWORD" ticketlens -e "SELECT id, status, category FROM tickets;"'
```

Remove it with `kubectl delete namespace ticketlens` (this also deletes the volume).

**kind or minikube** instead of Docker Desktop: load the image into the cluster after building it
(`kind load docker-image ticketlens-api:local` or `minikube image load ticketlens-api:local`).

### E. Kubernetes: API only (no database, no persistent volume)

The overlay `k8s/overlays/local-nodb` removes MySQL entirely: **no StatefulSet, no PersistentVolumeClaim, no
PersistentVolume, no Secret**. The API runs with no database URL, so it keeps tickets in the pod's memory, and
they are lost when the pod restarts. It runs **one replica**, because two pods would each hold different tickets.
Use it for a quick look at the API on any cluster.

```bash
docker build -t ticketlens-api:local .
kubectl config use-context docker-desktop
kubectl apply -k k8s/overlays/local-nodb
kubectl -n ticketlens rollout status deployment/ticketlens-api --timeout=300s
kubectl -n ticketlens get pods,pvc          # one API pod; "No resources found" for PVCs
kubectl -n ticketlens port-forward svc/ticketlens-api 8080:80
```

Open **http://127.0.0.1:8080/docs**. `/readyz` shows `"storage":"MemoryStore"`. Remove it with
`kubectl delete namespace ticketlens`. (Options D and E use the same namespace: delete one before applying the other.)

---

## Deploy to AWS (EKS)

**Prerequisites:** AWS CLI v2 signed in, Terraform ≥ 1.10, kubectl, Helm, Docker, and access to Amazon Nova 2 Lite
on Bedrock in `ap-southeast-2` (Amazon's own models are normally available on first use; if a call returns
`AccessDeniedException`, check the model in the Bedrock console).

### 0. Using your own AWS account or a fork of this repository

These values point at the author's AWS account and repository. Change them first:

| File | Value | Change to |
|---|---|---|
| `infra/terraform/variables.tf` | `github_repository`, `github_owner_id`, `github_repository_id` | Your fork, and its IDs: `curl -s https://api.github.com/repos/<owner>/<repo>` → `.id` and `.owner.id` |
| `k8s/overlays/eks/kustomization.yaml` | `images[0].newName` (`940702769351.dkr.ecr...`) | Your ECR repository: `terraform output -raw ecr_repository_url` |
| `k8s/overlays/eks/kustomization.yaml` | `loadBalancerSourceRanges` (`182.69.13.149/32`) | The addresses allowed to call the API: `curl -s https://checkip.amazonaws.com` |
| `.github/workflows/ci-cd.yml` | `AWS_DEPLOY_ROLE_ARN` | `terraform output -raw github_deploy_role_arn` |

The region (`ap-southeast-2`) is a Terraform variable; if you change it, change `AWS_REGION` in the workflow too.

### 1. Infrastructure (Terraform, ~20 minutes)

```bash
cd infra/terraform
cat > terraform.tfvars <<'EOF'
kubernetes_version  = "1.36"
admin_cidrs         = ["0.0.0.0/0"]   # GitHub-hosted runners need this; IAM sign-in is still required.
                                      # Without the pipeline, your own IP is enough: ["x.x.x.x/32"]
node_instance_types = ["t3.small"]    # also launches on AWS Free plan accounts
# alarm_email       = "you@example.com"
EOF
terraform init
terraform plan -out all.tfplan
terraform apply all.tfplan
aws eks update-kubeconfig --region ap-southeast-2 --name ticketlens-eks --alias ticketlens-eks
kubectl --context ticketlens-eks get nodes                 # 2 nodes Ready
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
cd ../..
```

Its AWS permissions come from the Pod Identity association Terraform created for
`kube-system/aws-load-balancer-controller`.

### 3. Database Secret (once per cluster)

```bash
bash k8s/overlays/eks/create-db-secret.sh
```

Generates random MySQL passwords inside the cluster. Nothing is written to disk, printed or committed.

### 4. Application

**With the pipeline:** set the repository variable `DEPLOY_TO_EKS` to `true`, then push to `main` (or run the
workflow from the Actions tab). It builds the image, pushes it to ECR, scans it and deploys it.

**By hand:** build and push the image tagged with the commit, then apply the overlay with that tag:

```bash
REPO=$(cd infra/terraform && terraform output -raw ecr_repository_url)
TAG=$(git rev-parse --short HEAD)
aws ecr get-login-password --region ap-southeast-2 | docker login --username AWS --password-stdin ${REPO%%/*}
docker build --platform linux/amd64 -t $REPO:$TAG . && docker push $REPO:$TAG
(cd k8s/overlays/eks && sed -i "s|newTag: .*|newTag: $TAG|" kustomization.yaml)
kubectl --context ticketlens-eks apply -k k8s/overlays/eks
kubectl --context ticketlens-eks -n ticketlens rollout status deployment/ticketlens-api --timeout=300s
kubectl --context ticketlens-eks -n ticketlens get svc ticketlens-api   # EXTERNAL-IP = the API's address
```

The load balancer takes 2–3 minutes to become active. Then open `http://<EXTERNAL-IP>/docs`. On EKS the API runs
with `TICKETLENS_LLM_MODE=bedrock`, two replicas spread across the nodes, and MySQL on an encrypted gp3 EBS volume.

---

## CI/CD (GitHub Actions)

[`.github/workflows/ci-cd.yml`](.github/workflows/ci-cd.yml)

| Trigger | Jobs |
|---|---|
| Pull request | **test**: ruff, pytest, render all three Kustomize overlays, `terraform fmt` + `validate` → **build-image**: the Docker image builds and is scanned with **Grype** |
| Push to `main` | **test** → **deploy**: OIDC sign-in, build, push to ECR as `<commit>`, **Grype** scan and the ECR scan, `kubectl apply -k`, wait for the rollout, smoke test `/readyz` from inside a pod, **automatic `rollout undo`** if anything fails |

- **Deploying is switched on per environment.** The deploy job runs only when the repository variable
  **`DEPLOY_TO_EKS`** is `true` (Settings → Secrets and variables → Actions → Variables). While the AWS
  environment is torn down it is unset, so pushes run the tests and skip the deploy.
- **No AWS keys in GitHub.** The job requests a GitHub OIDC token. IAM role `ticketlens-github-deploy` trusts only
  this repository's `main` branch, identified by the repository's and owner's numeric IDs
  (`repo:sureshallit@288221381/ticketlens@1479068704:ref:refs/heads/main`), so a re-created repository with the
  same name is not trusted. The role can push to this one ECR repository and describe this one cluster; an EKS
  access entry lets it deploy.
- Deploys never overlap (`concurrency: deploy-dev`) and a rollout in progress is never cancelled.
- `RollingUpdate` (`maxUnavailable: 0`), the readiness probe and the PodDisruptionBudget mean no downtime during a deploy.
- Grype results appear in each run's summary, in the repository's **Security → Code scanning** tab and as the
  `grype-report` artifact. They are reported, not used to fail the build ([`security/grype/`](security/grype/README.md)).

---

## Security

| Area | What is in place |
|---|---|
| **Identity** | No long-lived keys. Pods: EKS Pod Identity. Pipeline: GitHub OIDC. People: short-lived `aws login` sessions |
| **Least privilege** | API role: `bedrock:InvokeModel` on one model. Deploy role: one ECR repo + one cluster. LB controller and EBS CSI: their own roles |
| **Network** | Nodes and pods in private subnets; the NLB admits listed source IPs only; Kubernetes NetworkPolicies (enforced by the VPC CNI): default deny, API on 8000 only, MySQL only from API pods |
| **Cluster API** | IAM sign-in plus an EKS access entry required. Production: private endpoint, deploys from inside the VPC |
| **Secrets** | MySQL passwords generated in the cluster, never in git. Kubernetes Secrets encrypted with a KMS key. Production: AWS Secrets Manager + External Secrets Operator, or RDS-managed passwords |
| **Containers** | Non-root (UID 10001), read-only root file system, all Linux capabilities dropped, no privilege escalation, seccomp `RuntimeDefault`. Every image scanned with **Grype** in the pipeline and by ECR on push. Results and analysis of the deployed image: [`security/grype/`](security/grype/README.md) |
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

Pod logs stay on the nodes (read with `kubectl logs`). Production additions: a Fluent Bit DaemonSet or CloudWatch
Container Insights to ship them to CloudWatch Logs, OpenTelemetry tracing, and an alarm on the API's 5xx rate.

---

## Troubleshooting

| Symptom | Check |
|---|---|
| `/readyz` returns 503 | The database is down or starting: `kubectl -n ticketlens get pods`, `kubectl -n ticketlens logs mysql-0` (Compose: `docker compose logs mysql`) |
| `POST /tickets` returns 422 | Invalid input; the response says which field and why (e.g. subject shorter than 3 characters) |
| `POST /tickets` returns 502 | Bedrock failed; the ticket is saved as `FAILED` with the error. Check the API logs and the dashboard's client and server errors. `AccessDeniedException`: the role or model access. `ExpiredToken` locally: sign in again and re-export credentials |
| Local Kubernetes pod `ErrImageNeverPull` / `ImagePullBackOff` | Build the image first (`docker build -t ticketlens-api:local .`); on kind or minikube, load it into the cluster |
| Port 8000 already in use | Another option is still running: `docker compose down`, `docker stop ticketlens`, or use another port (`-p 8001:8000`) |
| API pods `Pending` | `kubectl describe pod`: usually no CPU, memory or pod slots on the nodes |
| Load balancer has no address | `kubectl -n kube-system logs deploy/aws-load-balancer-controller` |
| Load balancer times out | Your IP is not in `loadBalancerSourceRanges`, or no healthy targets (dashboard) |
| Pipeline: `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The run is not on `main` of this repository, or the repository/owner IDs in `variables.tf` do not match |
| Pipeline: `kubectl` times out | The EKS endpoint does not admit GitHub's addresses (`admin_cidrs`) |
| Node group stuck creating | On the AWS Free plan only free-tier instance types can launch (`t3.small` qualifies, `t3.medium` does not) |

---

## Cost

About **$0.29 per hour** while the AWS environment runs (ap-southeast-2), roughly $7 per day:

| Item | $/hour |
|---|---|
| EKS control plane | 0.10 |
| NAT gateway | 0.059 |
| 2 × t3.small | 0.053 |
| Network Load Balancer | 0.025 |
| CloudWatch Logs (EKS audit logs) | ~0.03 |
| Public IPv4 addresses (3) | 0.015 |
| EBS, ECR, KMS, alarms, Bedrock | cents |

Amazon Nova 2 Lite costs a fraction of a cent per ticket. The local options cost nothing. The AWS environment is
created for testing and demos and destroyed afterwards.

## Tear down

**Local:** `docker compose down -v`, `docker stop ticketlens`, or `kubectl delete namespace ticketlens`.

**AWS:** delete the Kubernetes resources first. The load balancer and the EBS volume are created by Kubernetes,
and Terraform cannot delete the VPC while the load balancer exists.

```bash
kubectl --context ticketlens-eks delete namespace ticketlens --wait
helm uninstall aws-load-balancer-controller -n kube-system --kube-context ticketlens-eks
cd infra/terraform && terraform destroy
```

The KMS key stays in "pending deletion" for 7 days (the AWS minimum) and is then deleted automatically.

---

## What I would add for production

- **Amazon RDS for MySQL (Multi-AZ)** instead of the in-cluster StatefulSet, with Alembic migrations as a Kubernetes Job
- **ALB + ACM certificate (HTTPS) + AWS WAF**, a custom domain, and authentication (API keys or Cognito)
- **Private EKS endpoint** with deploys from inside the VPC; **Terraform remote state** in S3 with locking
- **Secrets Manager** with External Secrets Operator; **Karpenter** or Cluster Autoscaler and a Horizontal Pod Autoscaler
- **Asynchronous analysis** (SQS + worker) for high volumes, with retries, and Bedrock Guardrails
- **Argo CD** (GitOps) and separate dev and prod environments with approvals
- **Centralised logs** (Fluent Bit → CloudWatch Logs) and a smaller base image (distroless) to cut the scan findings
