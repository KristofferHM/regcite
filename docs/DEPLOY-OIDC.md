# Deploying with OIDC (RC-19)

Two parts, each with one job:

- **`scripts/setup-oidc.sh`, once**, by the subscription's owner in Azure Cloud Shell. It does the Azure side: an
  identity GitHub can become, trusted for one repository and one environment, with rights on one resource group, and
  a registry with its admin user on.
- **`.github/workflows/deploy.yml`, every time.** Started by hand on `main`. It builds the image in the registry,
  deploys it by digest, waits for `/healthz`, and smoke-tests the deployed app with one cited answer and one refusal
  taken from the golden set. No client secret exists anywhere: GitHub presents a short-lived OIDC token that Azure
  accepts only for the subject `repo:KristofferHM/regcite:environment:demo`.

Nothing deploys from the development machine; it has no Azure CLI.

## Once: the setup

The resource group, its Container Apps environment and the app must exist; `deploy/azure-deploy.sh` makes them. Then,
in Azure Cloud Shell:

```
curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/scripts/setup-oidc.sh | bash
```

It refuses a resource group not tagged `project=regcite`, and finds the container app and the registry in the group
rather than assuming their names. If the group has no registry it stops: a registry is billed daily and is not part
of the Container Apps free grant. Check the price, then run it again with `--create-registry` to make a Basic one:

```
curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/scripts/setup-oidc.sh | bash -s -- --create-registry
```

With two apps or two registries in the group it stops and asks which one, through `CONTAINER_APP=...` or
`ACR_NAME=...`. A group other than `regcite-demo` is given by `RESOURCE_GROUP=...`. Every step is skipped if already
done, so running it again is safe.

At the end it prints six `gh secret set` and `gh variable set` lines. Paste them anywhere `gh` is signed in to the
repository. The secrets are the three identifiers `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID`,
none of them a credential. The variables are `ACR_NAME`, `CONTAINER_APP` and `RESOURCE_GROUP`, because the repository
does not record which registry and app exist. Then:

```
gh workflow run deploy.yml
```

A new role assignment can take a few minutes to apply. If the first run fails at login, run it again.

## Every time: the deploy

`gh workflow run deploy.yml` (or Actions, deploy, Run workflow, on `main`). The run summary names the deployed digest,
the URL and the image that ran before. A run on any other branch fails at its first step; a run without the six
values fails at its second, naming what is missing. On failure the log ends with the app's revisions and its last 200
log lines.

## How the app reads the registry

The app first pulled a public image, so it held no credentials. A private registry is not readable until it does.
Each deploy reads the registry's admin credential, masks it in the log, sets it on the app with
`az containerapp registry set` (stored as an app secret), and checks the app's registry entry before deploying.
Admin credentials rather than a managed identity with AcrPull: the deploy identity has Contributor on the resource
group only, which cannot create role assignments, and giving the deploy Owner would be worse than one stored registry
password. To rotate it: `az acr credential renew --name <ACR_NAME> --password-name password`, then run the deploy.

## Rollback

Redeploy the previous digest. Each run's summary records the image that ran before it. The registry also lists
every build, newest first:

```
az acr repository show-manifests --name <ACR_NAME> --repository regcite --orderby time_desc -o table
az containerapp update -n <CONTAINER_APP> -g <RESOURCE_GROUP> --image <ACR_NAME>.azurecr.io/regcite@sha256:<digest>
```

**Before the first workflow deploy**, the app ran
`kristofferhm/regcite@sha256:f19587a35c2d0bf845e9de30c87f5bde5f91a59b82deba4b2810f7ba49f2119d` from Docker Hub
(`deploy/azure-deploy.sh` pins the same digest from `ghcr.io`). To go back to it, a public image needing no
credentials:

```
az containerapp update -n <CONTAINER_APP> -g <RESOURCE_GROUP> --image docker.io/kristofferhm/regcite@sha256:f19587a35c2d0bf845e9de30c87f5bde5f91a59b82deba4b2810f7ba49f2119d
```

Tags are the commit SHA of each build, so `az acr repository show --name <ACR_NAME> --image regcite:<sha>` gives the
digest of a known commit.

## When the trust breaks

- **The app registration was deleted or recreated:** run `setup-oidc.sh` again. It makes a new registration, credential
  and role, and prints a new `AZURE_CLIENT_ID`; paste the new `gh secret set AZURE_CLIENT_ID` line.
- **The federated credential:** it has no expiry date and holds no secret, so there is nothing to rotate. It stops
  working only if it is deleted, or if the repository, its owner or the environment `demo` is renamed. The subject
  must then change: delete the old credential in Entra and run the script again.
- **The resource group was deleted** (`scripts/teardown.sh`): the role went with it. Run `deploy/azure-deploy.sh`,
  then `setup-oidc.sh` again, then paste its lines.

## Do not mix the two deploy paths

`deploy/azure-deploy.sh` still pins a GHCR image by digest. Run against an existing app, it moves the app back to that
image. Once the workflow deploys from the registry, use the script only to create the environment, or roll back with
the workflow's digests as above.
