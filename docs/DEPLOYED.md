# What is deployed

Rewritten by hand after each deploy from what the live app answers, not from the repository. Last
checked 2026-12-10 (UTC), straight after the deploy.

| | |
|---|---|
| URL | https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io |
| Deploy run | [48667436949](https://github.com/KristofferHM/regcite/actions/runs/48667436949), `gh workflow run deploy.yml --ref main`: success, smoke test included |
| Commit | `24c6f705ca25b6febf8cc96a242fc7bd225377a1` (main) |
| Image | `regcitectr.azurecr.io/regcite@sha256:45fecc7a054e67cd022d1b4e397952335925b21d8806f0cc42d946b1de1b6981` |
| Revision | `regcite--0000003` |
| Rolled back to, if needed | `regcitectr.azurecr.io/regcite@sha256:b90eb2c4a2c95949d4b38c6685fa6e286992e60b08bf20e4e5f691c4aa2e8841` (the image before this run) |

**Tied to the commit from outside.** Every response carries `X-RegCite-Commit`, and `/healthz` gives
`commit` and `revision`; the deploy workflow builds the commit in as `REGCITE_COMMIT`. Live:
`X-RegCite-Commit: 24c6f705ca25b6febf8cc96a242fc7bd225377a1`, `"revision": "regcite--0000003"`.
Before this deploy the live app named no commit and `/metrics` answered 404: it was behind the
repository (field note 1).

## The three checks

1. **`/healthz`: 200**, in 0.16 to 0.19 s over three requests from a laptop in Norway (warm).
   `status ok`, profile `maritime`, 1132 passages, hybrid index (bge-small-en-v1.5), index loaded in
   630 ms at start. Annex tables are not indexed live: `--include-annexes` is off by default.
2. **`/metrics`: 200, JSON.** After four extractive questions: `requests_total 4`, refusal rate 0.5
   (2 `out_of_scope`), verification 70/70 = 1.0, stage p50/p95 in ms: retrieval 11.8/58.1,
   extraction 0.8/1.4, verification 0.0/4.6, total 17.7/59.0. `model.questions 0`, no tokens; cost
   is null: "no price configured".
3. **The page shows both modes' numbers, but only one mode can be asked.** The table "Both modes on
   the golden set" (`#modes`) reads: extractive 13/14 items passed (measured 2026-12-03), generated
   10/14 with `nvidia:nvidia/nemotron-3.5-lightning-30b-a3b` (measured 2026-12-08), verification rate
   1.0000 against 0.9821. These are committed records, not live runs. The form offers extractive
   only.

## One question in each mode, live

- **Extractive**, "What must a monitoring plan contain?": answered, 35 verified quotes, the first
  MRV article 6(3); 335 ms for the whole request from the laptop. "How much does an allowance
  cost?": refused, `out_of_scope`, "The question asks for a price or a cost, which RegCite does not
  give."
- **Generated**: HTTP 503, "Generated mode is off on this server: start it with
  REGCITE_LLM_PROVIDER set." The app has no `REGCITE_LLM_PROVIDER`, so no generator. For the
  provider measured above it would also need `NVIDIA_API_KEY` (and `REGCITE_LLM_MODEL` optionally),
  set as Container Apps secrets by the owner, never from a workflow. **Generated mode does not run
  live.**
