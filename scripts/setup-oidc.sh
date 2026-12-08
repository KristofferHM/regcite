#!/usr/bin/env bash
# One-time Azure side of the deploy workflow (RC-19). Runs in Azure Cloud Shell, by the subscription's owner:
#
#   curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/scripts/setup-oidc.sh | bash
#
# With no registry in the resource group yet, it stops and says so; to let it create one (billed daily, not part of
# the Container Apps free grant), run it again with:
#
#   curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/scripts/setup-oidc.sh | bash -s -- --create-registry
#
# What it does, each step only if not already done, so a second run changes nothing:
#   1. an Entra app registration and service principal, regcite-github-deploy;
#   2. a federated credential trusting exactly repo:KristofferHM/regcite:environment:demo; no client secret is made;
#   3. Contributor for that principal on the resource group only, never the subscription;
#   4. the container app pulls from the registry by its own managed identity (AcrPull on the registry), which the
#      deploy principal could not grant itself: Contributor cannot assign roles;
#   5. prints the gh commands that store the three identifiers and the three names in the repository.
# It refuses a resource group that is not tagged project=regcite. It prints identifiers, never a secret: none exists.
set -euo pipefail

RG="${RESOURCE_GROUP:-regcite-demo}"
REPO="KristofferHM/regcite"
SUBJECT="repo:${REPO}:environment:demo"
ISSUER="https://token.actions.githubusercontent.com"
AUDIENCE="api://AzureADTokenExchange"
APP_NAME="regcite-github-deploy"
CREDENTIAL="github-demo-environment"
CREATE_REGISTRY=0
[ "${1:-}" = "--create-registry" ] && CREATE_REGISTRY=1

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v az >/dev/null || fail "az is not on PATH; run this in Azure Cloud Shell"

say "Account"
az account show --query '{subscription:name, id:id, user:user.name}' -o table || fail "not signed in: run az login"
SUB="$(az account show --query id -o tsv)"
TENANT="$(az account show --query tenantId -o tsv)"

say "Resource group $RG"
az group show -n "$RG" >/dev/null 2>&1 || fail "resource group $RG does not exist; create the app first with deploy/azure-deploy.sh"
TAG="$(az group show -n "$RG" --query 'tags.project' -o tsv 2>/dev/null || true)"
[ "$TAG" = "regcite" ] || fail "resource group $RG is not tagged project=regcite; refusing to touch it"
RG_ID="$(az group show -n "$RG" --query id -o tsv)"
echo "tagged project=regcite"

say "Container app (discovered, not assumed)"
if [ -n "${CONTAINER_APP:-}" ]; then
  APP="$CONTAINER_APP"
  az containerapp show -n "$APP" -g "$RG" >/dev/null 2>&1 || fail "no container app $APP in $RG"
else
  APPS="$(az containerapp list -g "$RG" --query '[].name' -o tsv)"
  COUNT="$(printf '%s' "$APPS" | grep -c . || true)"
  [ "$COUNT" = 1 ] || fail "found $COUNT container apps in $RG ($APPS); name one: CONTAINER_APP=<name> bash setup-oidc.sh"
  APP="$APPS"
fi
echo "$APP"

say "Container registry (discovered, not assumed)"
if [ -n "${ACR_NAME:-}" ]; then
  ACR="$ACR_NAME"
  az acr show -n "$ACR" -g "$RG" >/dev/null 2>&1 || fail "no registry $ACR in $RG"
else
  REGISTRIES="$(az acr list -g "$RG" --query '[].name' -o tsv)"
  COUNT="$(printf '%s' "$REGISTRIES" | grep -c . || true)"
  if [ "$COUNT" = 1 ]; then
    ACR="$REGISTRIES"
  elif [ "$COUNT" = 0 ]; then
    [ "$CREATE_REGISTRY" = 1 ] || fail "no container registry in $RG. A registry is billed daily and is not part of the
Container Apps free grant; check the price page, then run this again with --create-registry to create a Basic one."
    # Registry names are global: derived from the subscription so that a re-run finds the same one.
    ACR="regcite$(printf '%s' "$SUB" | sha256sum | cut -c1-10)"
    az acr create -n "$ACR" -g "$RG" --sku Basic --admin-enabled false -o none
    echo "created $ACR (Basic, admin user off)"
  else
    fail "found $COUNT registries in $RG ($REGISTRIES); name one: ACR_NAME=<name> bash setup-oidc.sh"
  fi
fi
ACR_ID="$(az acr show -n "$ACR" -g "$RG" --query id -o tsv)"
LOGIN_SERVER="$(az acr show -n "$ACR" -g "$RG" --query loginServer -o tsv)"
echo "$ACR ($LOGIN_SERVER)"

say "The app pulls from $ACR by its own identity"
PULLER="$(az containerapp show -n "$APP" -g "$RG" --query identity.principalId -o tsv)"
if [ -z "$PULLER" ]; then
  az containerapp identity assign -n "$APP" -g "$RG" --system-assigned -o none
  PULLER="$(az containerapp show -n "$APP" -g "$RG" --query identity.principalId -o tsv)"
  echo "system-assigned identity added"
fi
if [ -z "$(az role assignment list --assignee "$PULLER" --scope "$ACR_ID" --role AcrPull --query '[].id' -o tsv)" ]; then
  az role assignment create --assignee-object-id "$PULLER" --assignee-principal-type ServicePrincipal \
    --role AcrPull --scope "$ACR_ID" -o none
  echo "AcrPull granted on $ACR"
else
  echo "AcrPull already granted"
fi
CONFIGURED="$(az containerapp show -n "$APP" -g "$RG" --query "properties.configuration.registries[?server=='$LOGIN_SERVER'].identity" -o tsv)"
if [ "$CONFIGURED" = "system" ]; then
  echo "registry already configured on the app"
else
  az containerapp registry set -n "$APP" -g "$RG" --server "$LOGIN_SERVER" --identity system -o none
  echo "registry configured on the app"
fi

say "App registration $APP_NAME"
CLIENT_ID="$(az ad app list --display-name "$APP_NAME" --query '[0].appId' -o tsv)"
if [ -z "$CLIENT_ID" ]; then
  CLIENT_ID="$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)"
  echo "created"
else
  echo "already exists"
fi
SP_ID="$(az ad sp show --id "$CLIENT_ID" --query id -o tsv 2>/dev/null || true)"
if [ -z "$SP_ID" ]; then
  SP_ID="$(az ad sp create --id "$CLIENT_ID" --query id -o tsv)"
  echo "service principal created"
fi

say "Federated credential for $SUBJECT"
FOUND="$(az ad app federated-credential list --id "$CLIENT_ID" --query "[?subject=='$SUBJECT'].name" -o tsv)"
if [ -n "$FOUND" ]; then
  echo "already trusted ($FOUND)"
else
  PARAMS="$(mktemp)"
  trap 'rm -f "$PARAMS"' EXIT
  cat >"$PARAMS" <<JSON
{"name": "$CREDENTIAL", "issuer": "$ISSUER", "subject": "$SUBJECT", "audiences": ["$AUDIENCE"],
 "description": "GitHub Actions deploy workflow, demo environment only"}
JSON
  az ad app federated-credential create --id "$CLIENT_ID" --parameters @"$PARAMS" -o none
  echo "created"
fi

say "Contributor on $RG only"
if [ -z "$(az role assignment list --assignee "$SP_ID" --scope "$RG_ID" --role Contributor --query '[].id' -o tsv)" ]; then
  az role assignment create --assignee-object-id "$SP_ID" --assignee-principal-type ServicePrincipal \
    --role Contributor --scope "$RG_ID" -o none
  echo "granted"
else
  echo "already granted"
fi
WIDER="$(az role assignment list --assignee "$SP_ID" --all --query "[?scope!='$RG_ID'].[roleDefinitionName, scope]" -o tsv)"
[ -z "$WIDER" ] || printf 'WARNING: %s also holds roles outside %s; remove them:\n%s\n' "$APP_NAME" "$RG" "$WIDER"

say "Paste these where gh is signed in to $REPO (identifiers, not secrets: no secret exists)"
cat <<EOF
gh secret set AZURE_CLIENT_ID --repo $REPO --body $CLIENT_ID
gh secret set AZURE_TENANT_ID --repo $REPO --body $TENANT
gh secret set AZURE_SUBSCRIPTION_ID --repo $REPO --body $SUB
gh variable set ACR_NAME --repo $REPO --body $ACR
gh variable set CONTAINER_APP --repo $REPO --body $APP
gh variable set RESOURCE_GROUP --repo $REPO --body $RG
EOF

say "Then, and every time you want to deploy main"
echo "gh workflow run deploy.yml --repo $REPO"
echo
echo "A new role can take a few minutes to apply; if the first run fails at login, run it again."
