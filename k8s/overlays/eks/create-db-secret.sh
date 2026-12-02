#!/usr/bin/env bash
# Creates the MySQL Secret with random passwords, once per cluster. Nothing is
# written to disk or printed. Re-running it keeps the existing Secret.
set -euo pipefail
CONTEXT="${1:-ticketlens-eks}"
NS=ticketlens

kubectl --context "$CONTEXT" get namespace "$NS" >/dev/null 2>&1 \
  || kubectl --context "$CONTEXT" create namespace "$NS"
if kubectl --context "$CONTEXT" -n "$NS" get secret ticketlens-db >/dev/null 2>&1; then
  echo "Secret ticketlens-db already exists; leaving it as it is."
  exit 0
fi

root_pw=$(openssl rand -hex 24)
app_pw=$(openssl rand -hex 24)
kubectl --context "$CONTEXT" -n "$NS" create secret generic ticketlens-db \
  --from-literal=MYSQL_ROOT_PASSWORD="$root_pw" \
  --from-literal=MYSQL_PASSWORD="$app_pw" \
  --from-literal=TICKETLENS_DATABASE_URL="mysql+asyncmy://ticketlens:${app_pw}@mysql:3306/ticketlens?charset=utf8mb4"
echo "Secret ticketlens-db created."
