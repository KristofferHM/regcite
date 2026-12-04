#!/usr/bin/env bash
# Deploy RegCite to Azure Container Apps, from Azure Cloud Shell, on any device.
#
#   curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/deploy/azure-deploy.sh | bash
#
# Optional: pass an email for the budget alerts as the first argument.
#   ... | bash -s -- you@example.com
#
# Everything here is idempotent: re-running it converges instead of duplicating. It creates only inside a resource
# group tagged project=regcite and refuses to touch a group that is not. It never deletes anything.
set -euo pipefail

RG="regcite-demo"
LOC="swedencentral"
ENV_NAME="regcite-env"
APP="regcite"
# Pinned by digest, not by tag: a rollback names exactly what it returns to.
IMAGE="ghcr.io/kristofferhm/regcite@sha256:f19587a35c2d0bf845e9de30c87f5bde5f91a59b82deba4b2810f7ba49f2119d"
BUDGET="regcite-monthly"
EMAIL="${1:-kristoffer_harr_martinsen@hotmail.com}"

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v az >/dev/null || fail "az is not on PATH; run this in Azure Cloud Shell"

say "Account"
az account show --query '{name:name, id:id, user:user.name}' -o table || fail "not signed in: run az login"

SUB="$(az account show --query id -o tsv)"

if az group show -n "$RG" >/dev/null 2>&1; then
  TAG="$(az group show -n "$RG" --query 'tags.project' -o tsv 2>/dev/null || true)"
  [ "$TAG" = "regcite" ] || fail "resource group $RG exists but is not tagged project=regcite; refusing to touch it"
  say "Resource group $RG already exists and is tagged project=regcite"
else
  say "Creating resource group $RG in $LOC"
  az group create -n "$RG" -l "$LOC" --tags project=regcite owner=kristoffer -o table >/dev/null
  echo "created"
fi

say "Container Apps environment"
if az containerapp env show -n "$ENV_NAME" -g "$RG" >/dev/null 2>&1; then
  echo "already exists"
else
  az containerapp env create -n "$ENV_NAME" -g "$RG" -l "$LOC" --logs-destination none -o none
  echo "created"
fi

say "Budget: $BUDGET (notifications only - the app's own caps are the brake)"
BUDGET_JSON="$(mktemp)"
trap 'rm -f "$BUDGET_JSON"' EXIT
cat >"$BUDGET_JSON" <<JSON
{"properties":{"category":"Cost","amount":5,"timeGrain":"Monthly",
 "timePeriod":{"startDate":"$(date -u +%Y-%m-01)"},
 "notifications":{
  "at50":{"enabled":true,"operator":"GreaterThanOrEqualTo","threshold":50,"contactEmails":["$EMAIL"]},
  "at80":{"enabled":true,"operator":"GreaterThanOrEqualTo","threshold":80,"contactEmails":["$EMAIL"]},
  "at100":{"enabled":true,"operator":"GreaterThanOrEqualTo","threshold":100,"contactEmails":["$EMAIL"]}}}}
JSON
az rest --method put \
  --url "https://management.azure.com/subscriptions/$SUB/resourceGroups/$RG/providers/Microsoft.Consumption/budgets/$BUDGET?api-version=2023-11-01" \
  --body @"$BUDGET_JSON" -o none
echo "budget 5/month with alerts at 50, 80 and 100 percent, to $EMAIL"

say "Container app"
if az containerapp show -n "$APP" -g "$RG" >/dev/null 2>&1; then
  echo "exists; moving it to the pinned image"
  az containerapp update -n "$APP" -g "$RG" --image "$IMAGE" -o none
else
  az containerapp create -n "$APP" -g "$RG" --environment "$ENV_NAME" \
    --image "$IMAGE" --target-port 8501 --ingress external \
    --min-replicas 0 --max-replicas 1 --cpu 0.5 --memory 1.0Gi -o none
  echo "created, scaled to zero, one replica maximum"
fi

FQDN="$(az containerapp show -n "$APP" -g "$RG" --query properties.configuration.ingress.fqdn -o tsv)"
say "Waiting for the first cold start at https://$FQDN"
for i in $(seq 1 40); do
  if curl -fsS --max-time 10 "https://$FQDN/healthz" >/dev/null 2>&1; then
    echo "healthy after ${i}0 seconds or less"
    break
  fi
  [ "$i" = 40 ] && fail "not healthy after about 7 minutes; check: az containerapp logs show -n $APP -g $RG --tail 50"
  sleep 10
done

say "Smoke test"
curl -fsS --max-time 20 "https://$FQDN/healthz" && echo
CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "https://$FQDN/")"
echo "page: HTTP $CODE"
CODE="$(curl -s -o /dev/null -w '%{http_code}' --max-time 60 -H 'content-type: application/json'   -d '{"question": "What must the monitoring plan contain?"}' "https://$FQDN/ask")"
echo "api: POST /ask HTTP $CODE"

say "Done"
printf 'URL: https://%s\n' "$FQDN"
printf 'Image: %s\n' "$IMAGE"
printf 'Teardown: az group delete -n %s --yes --no-wait   (this deletes everything in the group)\n' "$RG"
