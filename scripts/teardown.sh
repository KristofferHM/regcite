#!/usr/bin/env bash
# Remove the RegCite demo environment. Runs in Azure Cloud Shell (no az on the development machine).
#
#   curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/scripts/teardown.sh | bash
#
# It deletes exactly one resource group, the one it names and you retype, and only if that group is tagged
# project=regcite. Absence is verified before it exits 0. A second run succeeds harmlessly.
set -euo pipefail

RG="regcite-demo"
TAG_KEY="project"
TAG_VALUE="regcite"

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

command -v az >/dev/null || fail "az is not on PATH; run this in Azure Cloud Shell"

say "What this will delete"
az account show --query '{subscription:name, id:id, user:user.name}' -o table || fail "not signed in: run az login"
printf 'Resource group: %s\n' "$RG"

if ! az group show -n "$RG" >/dev/null 2>&1; then
  say "Already absent"
  echo "Resource group $RG does not exist. Nothing to delete. Exiting 0."
  exit 0
fi

TAG="$(az group show -n "$RG" --query "tags.$TAG_KEY" -o tsv 2>/dev/null || true)"
if [ "$TAG" != "$TAG_VALUE" ]; then
  fail "resource group $RG is not tagged $TAG_KEY=$TAG_VALUE; refusing to delete something this script did not create"
fi

say "Resources inside it"
az resource list -g "$RG" --query '[].{name:name, type:type}' -o table

say "Typed confirmation"
printf 'Type the resource group name (%s) to delete it, anything else to abort: ' "$RG"
read -r ANSWER
[ "$ANSWER" = "$RG" ] || fail "aborted; nothing was deleted"

say "Deleting (this takes a minute or two)"
az group delete -n "$RG" --yes --no-wait

for i in $(seq 1 60); do
  if ! az group show -n "$RG" >/dev/null 2>&1; then
    say "Verified absent"
    echo "Resource group $RG no longer exists. Nothing is being billed for it."
    break
  fi
  [ "$i" = 60 ] && fail "still present after about 10 minutes: az group show -n $RG (it may be finishing)"
  sleep 10
done

say "Soft-deleted cognitive services accounts, if any survived"
# Azure OpenAI accounts are soft-deleted and keep the name; purge them only if one is named here.
az cognitiveservices account list-deleted --query '[].{name:name, location:location}' -o table 2>/dev/null || \
  echo "none listed (or the provider is not registered on this subscription)"

say "Done"
echo "The Container Apps environment, app, budget and any logs went with the group."
