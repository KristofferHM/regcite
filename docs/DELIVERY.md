# Delivery

Azure facts below were checked against Microsoft's pages on 2 Dec 2026. Recheck before deploying.

## No Docker on this machine

The development machine has neither Docker nor Podman (checked 2 Dec 2026). **Images are built and smoke-tested only in CI**, published by digest to GHCR, and never built locally. Local runs use `uv`. A container fault is therefore seen only after a push; keep the Dockerfile small and the CI log readable. Nothing in the demo depends on a local container.

The Azure CLI is also absent: deploy runs in Actions; `scripts/teardown.sh` runs in Azure Cloud Shell.

`deploy/azure-deploy.sh` is the deploy path that works from any device, including a phone: it runs in Cloud Shell as one
line — `curl -sSL https://raw.githubusercontent.com/KristofferHM/regcite/main/deploy/azure-deploy.sh | bash` — and is
idempotent, refuses a resource group not tagged `project=regcite`, pins the image by digest, waits for `/healthz`, and
smoke-tests the page. CI checks that it parses (`bash -n`). Do not paste a dozen commands into a phone keyboard; that is
how a delete runs before its create.

## Building the image

The image is built on every push by the `container` job and published to GHCR by `publish`; the deploy workflow
builds it again in the resource group's registry. Either of these builds it, from the repository root:

```
git push                                   # the `container` job in GitHub Actions builds and smoke-tests it
az acr build --registry <registry> --image regcite:<tag> .
```

Build from a clean checkout. The corpus and the model are fetched at build time by pinned digest, so **the image holds the regulation text and the index, and the repository still does not**. This replaces the earlier plan of an empty image with the index on Azure Files. Use a private registry unless the owner decides to republish the texts.

Container Apps ignores `HEALTHCHECK`: set the startup and readiness probes to HTTP GET `/healthz`. It sets no `PORT` by itself either: give it as an environment variable equal to the ingress target port, or use 8501. The server is plain HTTP (FastAPI behind uvicorn): no WebSocket, no session. It writes one JSON trace per request to standard output, so Container Apps sends them to Log Analytics; the question's text is not in them unless the server is started with `--log-questions`, which is for local debugging only. The ring behind `GET /trace/{id}` is in memory: lost on restart or scale to zero, and per replica.

## CI jobs

Planned jobs and built ones differ: `eval-gate` runs inside `tests` (`regcite eval`, with `agent-eval`), and
`eval-release` is not built. `publish` pushes the image to GHCR on `main`. The deploy path and its one-time setup are
in [DEPLOY-OIDC.md](DEPLOY-OIDC.md).

| Job | When | Blocks |
|---|---|---|
| `hygiene`: secret scan, no `data/`, no index | push, PR | merge |
| `lint` | push, PR | merge |
| `types` (strict) | push, PR | merge |
| `tests` (unit, provider and retriever contracts) | push, PR | merge |
| `eval-gate` (extractive) | push, PR | merge |
| `container`: build (the only place), offline smoke; no scan and no publishing yet | push, PR | merge |
| `eval-release` (Ollama; Azure if configured) | nightly, manual | deploy |
| `deploy` (OIDC, build in ACR, deploy by digest, then smoke; `deploy.yml`, RC-19) | `workflow_dispatch` only, refused off `main`; environment `demo` | – |

Corpus and model weights are fetched by pinned hash and kept in the CI cache, never as published artifacts. If EUR-Lex is unavailable and the cache is cold, `eval-gate` fails as infrastructure; it does not pass.

## Environments

- **local**: any profile; the reference environment.
- **ci**: extractive, ephemeral.
- **demo**: one Azure environment. Rollback is redeploying the previous image digest.

## Azure topology and limits relied on

| Service | Limit | Consequence |
|---|---|---|
| Container Apps, consumption | 180,000 vCPU-s, 360,000 GiB-s and 2 million requests free per subscription-month | scale to zero, max 1 replica; at 0.5 vCPU/1 GiB the grant is 100 running hours |
| AI Search Free (docs now brand it Foundry IQ) | 50 MB, 3 indexes, shared hardware, may be deleted when inactive, one free service | abort above 40 MB; rebuild script; no uptime claim |
| – same | no managed identity for outbound indexers | push documents ourselves; no indexers |
| – same | semantic ranker runs on Free within limits | not depended on; local reranker instead |
| Azure OpenAI | no general registration form; limited-access models are an exception; Tier 0 cannot request quota increases | existing access is not the same as usable quota |

Sources: [search limits](https://learn.microsoft.com/en-us/azure/search/search-limits-quotas-capacity), [search tiers](https://learn.microsoft.com/en-us/azure/search/search-sku-tier), [Container Apps billing](https://learn.microsoft.com/en-us/azure/container-apps/billing), [limited access](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/limited-access), [OpenAI quotas](https://learn.microsoft.com/en-us/azure/foundry/openai/quotas-limits).

Assumptions, as of 2026-12-18:

- ASSUMPTION, **still open**: vector fields work on Free (the limits page lists vector dimensions for it, but no separate vector quota). `uv run python scripts/azure_search_index.py --probe` tests it with one document, once the service exists. It has not been run.
- **Confirmed**: the owner's subscription has non-zero quota for one chat model. The `chat` deployment answers live ([DEPLOYED.md](DEPLOYED.md)).
- ASSUMPTION, **still open**: Azure OpenAI tokens are billed, with no permanent free allowance, so "free tier only" permits it solely against account credit. The price page and the owner confirm it.
- ASSUMPTION, **confirmed in part**: Sweden Central offers every service. Container Apps runs there ([DEPLOYED.md](DEPLOYED.md)). AI Search is open until the owner has created it.
- **Not needed, never tested**: role-based query access on Search Free. The owner has ruled out managed identity, so the adapter uses a query key ([ADR 0012](adr/0012-retriever-seam.md)).

The AI Search rows apply only to the optional `azure-search` retriever. The live app does not use it: its index is in the image ([ADR 0010](adr/0010-corpus-in-image.md)).

## Cost guardrail

1. **Prevention:** public traffic uses `extractive`; Azure generation needs a demo token; daily token and request caps in the app; max 1 replica; Log Analytics daily cap. Keep the Azure free-account spending limit on if the account has one.
2. **Detection:** resource-group budget with alerts at 50, 80 and 100 %. The owner sets its amount. Budgets only notify: they do not stop resources, cost data is typically 8–24 hours late and evaluation is daily. The app caps are the real brake.
3. **Removal:** `scripts/teardown.sh` prints the subscription and resource group, requires the group name to be typed, refuses a group lacking the `project=regcite` tag, deletes, waits and verifies. It also lists soft-deleted Azure OpenAI accounts for purging. Run it after the interview process; rehearse in Sprint 2.

## Secrets

- `.env` locally, ignored; `.env.example` holds names only.
- GitHub → Azure by OIDC, limited to the resource group and `demo` environment; no client secret.
- Managed identity for app → Azure OpenAI; keys only where identity is unsupported, held as Container Apps secrets.
- Logs redact authorization headers and omit question text by default.
