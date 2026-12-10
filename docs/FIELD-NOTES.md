# Field notes: the four times the demo lied

Each of these was found by using the system, not by reading it, and the test suite was green every time. Each entry gives what was claimed, what was true, how it was caught, and what now prevents it. The commits are the evidence.

## 1. The live page was one revision behind

**Claimed.** The README's "Live" link and the demo script presented the deployed instance as RegCite.

**True.** The instance ran the E11 image, pinned on 4 Dec 2026 (`3b2e233`). By 8 Dec, `main` had E13: generated mode, both modes side by side, the support check. A visitor to the live page saw a system days older than the repository it linked from. Nothing said so.

**Caught.** By comparing the deployed revision's image with `main`, not by any test: every test ran against the checkout, which was current.

**Now.** The deploy workflow (`66ead7d`) builds the commit being deployed, deploys it by digest, and fails unless the app then runs exactly that reference. It smoke-tests the deployed app with one cited answer and one refusal, and writes the digest it deployed and the one it replaced into the run summary. `tests/test_deploy_workflow.py` pins that shape.

**Still open.** Nothing alerts when `main` moves ahead of what is deployed. Deploying is a person's decision; the run summary is the record of it.

## 2. The page said "extractive" and nothing else

**Claimed.** Generated mode existed in the code, with a committed record (`7664c9a`, then `778e246`) and a page that shows both modes side by side (`b31eaa7`).

**True.** The running page offered extractive mode only. Part of that was note 1: the instance predated generated mode. Part would have survived a redeploy: the Dockerfile copied the extractive and agent records into the image but not `corpus/eval-generated-baseline.json`. An image built from `main` would have rendered "No generated run is recorded" beside the extractive figures.

**Caught.** By reading what the running page actually showed, then what the image would contain, while preparing the deploy. The page tests passed because they render from the checkout, where the file exists.

**Now.** The image copies the record (`9480926`). `test_the_image_carries_every_record_the_page_reads` (in `tests/test_metrics.py`) fails if any record a profile names is missing from the Dockerfile's copies, and `test_both_modes_side_by_side_name_model_date_and_commit` (in `tests/test_generate.py`) checks the page states both modes with model, date and commit.

## 3. A deploy step that did not deploy the repository

**Claimed.** `DEMO.md` said "deploy is one line in Cloud Shell" (`43990fd`; the line itself is `d1f5ebc`).

**True.** The line ran `deploy/azure-deploy.sh`, which creates the environment and deploys one image fixed by digest in the script. Following it deployed that pinned image, never the commit on `main`. No workflow could deploy `main` at all.

**Caught.** By trying to follow the document to put E13 live.

**Now.** `gh workflow run deploy.yml` (`66ead7d`, setup `a65b703`, registry credentials `1cc2764`): OIDC to Azure with no stored cloud secret, built in the registry, deployed by digest, smoke-tested before the run can go green. `DEMO.md` says so (`47029b4`). [DEPLOY-OIDC.md](DEPLOY-OIDC.md) warns that the old script still moves the app back to its pinned image.

## 4. A generated sentence its quote did not hold

**Claimed.** Generated mode showed only sentences backed by verified quotes, and the first record said so: verification rate 0.9661, 1 of 56 sentences dropped (`7664c9a`).

**True.** "Verified" meant the quote existed verbatim in the act, not that it supported the sentence beside it. On the running server, a sentence copied word for word from FuelEU Maritime Article 11(1) was shown under a verified quote from MRV Article 7(2)(e). Every number in the record was correct, and none of them could show this.

**Caught.** By reading a generated answer on the running page.

**Now.** A sentence is shown only if at least two thirds of its content words stand in its own verified quotes; otherwise it is dropped and counted as `not_supported_by_its_quotes` (`7dc6184`). Measured again (`778e246`): **9 of 47 sentences dropped**, all for that reason. That is the check working, not failing. The count is in the evaluation record, in every trace, and now in `GET /metrics` (`sentences_proposed`, `sentences_dropped`), so the dropping is seen on the live server, not only in an evaluation. On Azure the support check dropped none of 22; the one sentence dropped there quoted text not found in the act ([run](runs/generated-azure-chat-2026-12-10.md)).

## The pattern

All four passed every test, because each test checked the thing in the repository. Each failure was in the gap between the repository and what a user met: the deployed revision, the image's contents, a document's instructions, a sentence on a page. Each fix moves a check into that gap: a smoke test against the deployed URL, a test of the image's contents, a workflow instead of a sentence in a document, a counter on the live server.
