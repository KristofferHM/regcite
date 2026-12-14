# What is deployed

Rewritten by hand after each deploy from what the live app answers, not from the repository. Last
checked 2026-12-10 (UTC), straight after the deploy.

| | |
|---|---|
| URL | https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io |
| Deploy run | [49185482717](https://github.com/KristofferHM/regcite/actions/runs/49185482717), `gh workflow run deploy.yml --ref main`: success, smoke test included |
| Commit | `faa6addc37c844ec388058c2bcfc3eb0c1f63c2b` (main) |
| Image | `regcitectr.azurecr.io/regcite@sha256:ceeafe6b67b78989cfdc34b324f25f78cfff4e4d90a495206e18d41c9ff194a9` |
| Revision | `regcite--0000011` |
| Rolled back to, if needed | `regcitectr.azurecr.io/regcite@sha256:45fecc7a054e67cd022d1b4e397952335925b21d8806f0cc42d946b1de1b6981` (the image before this run) |

**Tied to the commit from outside.** Every response carries `X-RegCite-Commit`, and `/healthz` gives
`commit` and `revision`; the deploy workflow builds the commit in as `REGCITE_COMMIT`. Live:
`X-RegCite-Commit: faa6addc37c844ec388058c2bcfc3eb0c1f63c2b`, `"revision": "regcite--0000011"`.

## The three checks

1. **`/healthz`: 200**, in 0.16 to 0.19 s over three requests from a laptop in Norway (warm).
   `status ok`, profile `maritime`, 1132 passages, hybrid index (bge-small-en-v1.5), index loaded in
   630 ms at start. Annex tables are not indexed live: `--include-annexes` is off by default.
2. **`/metrics`: 200, JSON.** After four extractive questions: `requests_total 4`, refusal rate 0.5
   (2 `out_of_scope`), verification 70/70 = 1.0, stage p50/p95 in ms: retrieval 11.8/58.1,
   extraction 0.8/1.4, verification 0.0/4.6, total 17.7/59.0. `model.questions 0`, no tokens; cost
   is null: "no price configured".
3. **The page shows both modes' numbers, and both modes can be asked.** The table "Both modes on
   the golden set" (`#modes`) reads: extractive 13/14 items passed (measured 2026-12-03), generated
   10/14 — `nvidia:nvidia/nemotron-3.5-lightning-30b-a3b` (2026-12-08) and `azure:chat`
   (2026-12-10, verification 0.9730, refusal 1.0000). These are committed records, not live runs.
   The form offers `extractive` and `generated`; on 2026-12-12 generated mode answered live
   through `azure:chat` for the first time, after the image was found to be missing the `openai`
   extra.

## One question in each mode, live

- **Extractive**, "What must a monitoring plan contain?": answered, 35 verified quotes, the first
  MRV article 6(3); 335 ms for the whole request from the laptop. "How much does an allowance
  cost?": refused, `out_of_scope`, "The question asks for a price or a cost, which RegCite does not
  give."
- **Generated**, "By when must a company submit its emissions report each year?": **answered live**,
  `azure:chat`, 200 in 3.68 s of which 3.43 s was the model. Two sentences proposed, none dropped;
  both quotes verified against article 11(1) of 32015R0757, characters 24121–24415 and 24502–24835.
  2,136 prompt tokens and 301 completion tokens. The answer, in the act's own words:
  *"From 2019, by 30 April of each year, companies shall submit to the Commission and to the
  authorities of the flag States concerned, an emissions report concerning the greenhouse gas
  emissions and other relevant information for the entire reporting period for each ship under
  their responsibility."*
- **Generated, unanswerable**, "How much does an allowance cost?": **refused** in 0.21 s,
  `out_of_scope`, `provider: extractive` — the refusal happens before any model call, which is why
  it costs nothing and cannot be talked out of by the generator.
