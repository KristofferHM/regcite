# What is deployed

Rewritten by hand after each deploy from what the live app answers, not from the repository. Last
checked 2026-12-17 between 20:34 and 20:36 UTC, about twenty minutes after the deploy, from a laptop
in Norway, against the public URL only.

| | |
|---|---|
| URL | https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io |
| Deploy run | [50146369369](https://github.com/KristofferHM/regcite/actions/runs/50146369369), `gh workflow run deploy.yml --ref main`, 2026-12-17: success, smoke test included (`mrv-01: answered, 35 citation(s)`, `out-01: refused`) |
| Commit | `e95be41b0c5ebc609f1e6bb46aee7e9b643a1488` (main) |
| Image | `<registry>/regcite@sha256:ef39729711b42e5551ac4d6017f72b47e92126c6c6b901d797355d728409f2cd` |
| Revision | `regcite--0000015` |
| Roll back to, if needed | `<registry>/regcite@sha256:0300c3f4cac10a73ddf83a48d112ba34f3b548bda23e4250be570c31402281fc`, the image the app ran before this run (commit `b64b328`, revision `regcite--0000014`), as the run's "Find the app" step names it |

`<registry>` is the registry the deploy workflow names in `vars.ACR_NAME`; rolling back is
`az containerapp update --image` with that reference ([DEPLOY-OIDC.md](DEPLOY-OIDC.md)).

**The live commit is not the tag's commit.** `v1.0.0` is on the commit that wrote this file, which
changes documents only. The app runs its parent, `e95be41`, and no second deploy was made for a
documents-only commit.

**Tied to the commit from outside.** Every response carries `X-RegCite-Commit`, and `/healthz` gives
`commit` and `revision`; the deploy workflow builds the commit in as `REGCITE_COMMIT`. Live:
`x-regcite-commit: e95be41b0c5ebc609f1e6bb46aee7e9b643a1488`, `"revision": "regcite--0000015"`.

## The checks

1. **`/healthz`: 200** in 0.78 s. `status ok`, profile `maritime`, the three acts, 1132 passages (606,
   219, 307), each act's pinned sha256, hybrid index (`bge-small-en-v1.5`), index loaded in 568 ms
   at start, modes `extractive` and `generated`, question logging off.
2. **Extractive, answered.** "What must a monitoring plan contain?": 200 in 0.24 s, 35 quotes shown,
   35 checked and 35 verified, the first MRV article 6(3), characters 12937–13116. Trace: retrieval
   14.9 ms, extraction 1.1 ms, verification 3.5 ms, total 19.5 ms.
3. **Extractive, refused.** "How much does an allowance cost?": 200 in 0.17 s, `out_of_scope`, "The
   question asks for a price or a cost, which RegCite does not give. Searched: 32003L0087
   (02003L0087-20240301), 32015R0757 (02015R0757-20250101), 32023R1805 (original), articles only."
4. **Generated, answered through `azure:chat`.** One question, the only model call of the check: "By
   when must a company submit its emissions report each year?": 200 in 3.56 s, of which the model
   took 3,269 ms. Two sentences proposed, none dropped; both quotes verified against MRV article
   11(1), characters 24121–24415 and 24502–24835. 2,136 prompt and 301 completion tokens.
5. **The page shows both modes' records.** `#modes`, "Both modes on the golden set": extractive
   13/14 (2026-12-03, `378716d8e14e-dirty`), Azure `azure:chat` 10/14 (2026-12-10, `0f09216d1abe`),
   NVIDIA `nemotron-3.5-lightning-30b-a3b` 10/14 (2026-12-08, `7dc6184860c6`). These are committed
   records, not live runs.
6. **`--translate-question` is CLI-only on the live app.** The page offers no translation (the word
   does not occur in it), because the app is started without `REGCITE_TRANSLATE_QUESTION=on`. It was
   not exercised live.
7. **`/metrics`: 200, JSON.** Counted since the revision started (20:12:08 UTC): 5 requests (the
   deploy's two smoke questions and the three above), 4 extractive and 1 generated, refusal rate 0.4
   (2 `out_of_scope`), verification 72/72 = 1.0, total p50 21.1 ms and p95 3391 ms, one model
   question at 2,136 tokens in and 301 out. Cost per question is `null`: "no price configured".

## The guard on model-calling requests: in the code, not live

The live commit `e95be41` predates it: on the live app, generated mode is open to anyone with the
URL. In the code since then, `regcite serve` guards every request that calls a language model
(mode `generated` or `agent`, or a translated question); extractive requests are never guarded.
Two settings, read at start, where an invalid value stops the server before it opens a port:

| variable | default when unset | what it does |
|---|---|---|
| `REGCITE_RATE_LIMIT` | `10` | model-calling requests per client in the window; `0` turns the limit off. Over it: 429 with `Retry-After` |
| `REGCITE_RATE_WINDOW_SECONDS` | `3600` | the sliding window, in whole seconds |
| `REGCITE_API_KEY` | unset: no key asked | when set, a model-calling request needs `Authorization: Bearer <key>` or the key in the page's key field; without it, 401 |

**Neither is set on the live app.** Deployed as it is, a build with the guard would run with the
defaults: 10 model-calling requests per client per hour, and no key. A client is the first
`X-Forwarded-For` hop, which the client itself can write; the limit holds back a casual visitor,
not a determined one, and the table of clients is capped at 10,000, after which new clients are
refused until an entry expires. The limit is in memory, per replica, and starts empty at each
restart. `/healthz` reports under `guard` whether a key is required and the limit's numbers, never
the key. Setting `REGCITE_API_KEY` needs a Container Apps secret, not a plain variable; it has not
been done.

## Teardown

**The rehearsal was not run.** It deletes the live app, and the owner has not said yes to it in
writing. What follows comes from reading `scripts/teardown.sh`, `deploy/azure-deploy.sh`,
`scripts/setup-oidc.sh` and `.github/workflows/deploy.yml` at `e95be41`, not from running them.

**What `scripts/teardown.sh` deletes.** It deletes one resource group, `regcite-demo` (hard-coded),
with `az group delete --yes --no-wait`. It does so only if the group carries the tag
`project=regcite`, and only after the name is typed back. Then it waits until the group is gone, at
most about ten minutes. Everything inside the group goes with it: the Container Apps environment
(`regcite-env`), the app (`regcite`) with its revisions, its environment variables and secrets
(among them the Azure OpenAI settings that generated mode reads, and the registry password), the
container registry with every image in it (the rollback image above included), the budget, and the
Contributor role assignment that the deploy identity holds on the group. Outside the group it
deletes nothing: the GitHub OIDC app registration and its federated credential in Entra, and the
repository's secrets and variables, stay. At the end it *lists* soft-deleted Cognitive Services
accounts and purges none.

**Whether the Azure OpenAI resource would go with it** cannot be read from the repository. No
script creates it, and no committed file names its resource group. If it is in `regcite-demo`, the
teardown deletes it (soft-deleted, and listed at the end). If it is elsewhere, it survives. Before
anyone runs the teardown, read the list the script prints under "Resources inside it" ahead of
the typed confirmation. If an Azure OpenAI account appears there, stop.

**Can the redeploy recreate it? Not by `deploy.yml` alone.** The workflow updates an app that already
exists. It reads the app's address with `az containerapp show` and fails if there is none. It
creates no group, environment, app or registry, and sets no environment variable. After a teardown,
recreating takes these steps, and only the last is the workflow:

| removed by the teardown | recreated by | what is not recreated |
|---|---|---|
| resource group, environment, app, budget | `deploy/azure-deploy.sh` (Cloud Shell) | the app starts on the script's pinned GHCR image, not `main`; the environment gets a **new default domain**, so the live URL in README, DEMO and this file changes |
| container registry | `scripts/setup-oidc.sh` (only with its opt-in to create one) | the old images, so the rollback digest above is gone |
| the deploy identity's Contributor role on the group | `scripts/setup-oidc.sh` | — (the app registration and federated credential survive) |
| GitHub variables `ACR_NAME`, `CONTAINER_APP`, `RESOURCE_GROUP` | unchanged if the names are reused; `setup-oidc.sh` prints the lines to paste | — |
| the app's Azure OpenAI settings for generated mode | **nothing in the repository** | they were set outside the repository; no script or workflow sets them. Without them, the redeployed app serves extractive mode only, until they are set again |
| the current image | `gh workflow run deploy.yml --ref main` | — |

So a teardown followed by the documented redeploy brings back the extractive app at a new URL, and
loses generated mode until someone restores its settings by hand. This is in [NEXT.md](NEXT.md).
