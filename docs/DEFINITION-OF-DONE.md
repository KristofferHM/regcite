# Definition of done

## Story

- [ ] Every Given/When/Then has an automated test, or a named manual check with its output.
- [ ] Lint, strict types, tests and hygiene pass in CI.
- [ ] Evaluation ran if retrieval, prompts, refusal or corpus changed; flipped items were read.
- [ ] Works in the no-account profile, or the story is explicitly Azure-only.
- [ ] Owner read the diff and can explain it without the assistant.
- [ ] Docs describe what exists; any decision change updates its ADR.

## Sprint

- [ ] The roadmap gate passed, with a link to the run.
- [ ] Demo artefact recorded.
- [ ] Clean-clone run performed.
- [ ] Planned versus actual hours noted, build and owner separately; the next sprint cut to match.
- [ ] README status line updated, including what is missing.
- [ ] `ASSUMPTION:` items due this sprint confirmed or replaced.

Sprint 0 also: application submitted, or the owner's reason for waiting recorded.
Sprint 1 also: owner signed the golden set; baseline is from CI; the red run is kept.

## Release

- [ ] Every Must is done or appears in README as not done.
- [ ] PR and release evaluations pass; every published number links to a run, n and corpus hash.
- [ ] Owner's blind support review complete and reported, whatever it shows.
- [ ] Git history holds no corpus, index or secret. The image holds the pinned corpus and its vectors, never a
      secret, and its build refuses text whose digest does not match the manifest (ADR 0010). Offline smoke passed in
      CI (no local Docker).
- [ ] Azure: deployed, smoke-tested, alert verified, teardown and redeploy rehearsed; or declared undeployed.
- [ ] EUR-Lex attribution, snapshot date and non-advice notice visible.
- [ ] Demo rehearsed twice, once without a network.
