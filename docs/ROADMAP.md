# Roadmap

Twelve evenings, E1–E12, about 3.5 hours each: **42 hours**. ASSUMPTION: 1 point ≈ 1 hour; E3 confirms or refutes it.

**42 Must points fill 42 hours. There is no slack.** Any overrun triggers the cut order. Should stories (9 points) are stretch only and have no evening.

Of the 42: **35 build hours and 7 owner-only hours.**

| Owner-only work | Hours | Evenings |
|---|---|---|
| RC-24 application pack | 2 | E3 |
| RC-13a seed golden set (12 items) | 2 | E3–E4 |
| RC-13b full golden set, re-read, sign-off | 3 | E5–E7 |

The AI pair cannot do these or shorten them. Two further owner tasks have **no hours**: the blind support review at release, and reading every diff. The first needs a time outside the 42; the second comes out of build hours.

| Sprint | Evenings | Dates (Dec 2026) | Points |
|---|---|---|---|
| 0 | E1–E3 | Thu 3 – Sat 5 | 10 (build 8, owner 2) |
| – | off | Sun 6 | |
| 1 | E4–E8 | Mon 7 – Fri 11 | 18 (build 13, owner 5) |
| – | off | Sat 12 | |
| 2 | E9–E12 | Sun 13 – Wed 16 | 14 (build) |

Sprint 0 leaves 0.5 h, which starts RC-13a. Sprint 1 is five evenings, one over the brief's 3–4 days. The two off evenings are the only recovery room. If the start slips, shift dates and keep the order.

## Sprint 0: a cited answer (E1–E3)

**Goal:** one real question travels from a pinned EU act to a verified, cited answer on a laptop with no account.

| Evening | Work (hours) |
|---|---|
| E1 | RC-00 (1), RC-17 (1), RC-01a (1), RC-02a starts (0.5) |
| E2 | RC-02a (1.5), RC-08 (1), RC-04a (1) |
| E3 | RC-07a (1), **owner:** RC-24 (2), RC-13a starts (0.5) |

E1 also needs a GitHub remote, so CI can run, and the owner's Azure quota check.

**Gate:** from a clean clone, fetch → index → ask works offline after fetch; a tampered quote is rejected by a test; CI is green.
**Demo artefact:** terminal recording of one verified answer and one rejected tampered quote.

### Day-3 checkpoint, E3, Sat 5 Dec: submittable

The ad has no deadline and may close without notice, so by the end of E3:

- CV and cover letter are ready (kept outside this repository);
- the repository shows the working command-line slice over one act (MRV, articles only) and lists what is **not** built;
- the letter claims only what has run: no hybrid, reranking, front-end, Azure or metrics yet.

Submit that evening. Do not hold the application for Sprint 1.

## Sprint 1: measured retrieval (E4–E8)

**Goal:** hybrid retrieval with reranking and refusal is measured against the owner's golden set, and a regression fails the build.

| Evening | Work (hours) |
|---|---|
| E4 | RC-01b (1), RC-02b (1), **owner:** RC-13a (1.5) |
| E5 | RC-04b (2), **owner:** RC-13b (1.5) |
| E6 | RC-14 (3), **owner:** RC-13b (0.5) |
| E7 | **owner:** RC-13b re-read and sign-off (1), RC-05 (2), RC-09 starts (0.5) |
| E8 | RC-09 (1.5), RC-15 (2) |

Until sign-off on E7 the harness runs on toy rankings only, so nobody sees scores before the re-read.

**Gate:** owner signs off the golden set; baseline committed from a CI run; a deliberately degraded branch turns the gate red and the link is kept.
**Demo artefact:** evaluation table from CI plus the red run.

## Sprint 2: deployed and removable (E9–E12)

**Goal:** the same image answers on Azure within the cost guardrails and can be torn down with one command.

| Evening | Work (hours) |
|---|---|
| E9 | RC-18 (1), RC-07b (1), RC-12 (1), RC-10 starts (0.5) |
| E10 | RC-10 (1.5), RC-21 (1), RC-20 starts (1) |
| E11 | RC-20 (1), RC-19 (2.5) |
| E12 | RC-19 (0.5), RC-22 (1), RC-26 (2) |

Cost caps precede the first deploy. Release evaluation runs unattended in CI after E10.

**Gate:** generative release evaluation passes; deployed smoke test passes; budget alert exists; teardown **and redeploy** rehearsed once.
**Demo artefact:** the five-minute demo in DEMO.md, recorded as a fallback.

If Azure is blocked by the end of E11, release locally, record the blocker, and state in README that the Azure path is undeployed.

## Stretch, in order

RC-03 annexes and tables, RC-23 Azure AI Search, RC-11 agent loop, RC-16 ablation. Start one only when every Must due by that evening is done. RC-23's adapter was built on 2026-12-18 but not measured; Azure runs the local index, and the CV must not claim AI Search until it is.

## Cut order for Musts

1. RC-20 to basic request logs. 2. RC-05 reranking. 3. RC-19, with RC-22 and the Azure part of RC-21.

Never cut: verifier, refusal, owner-authored set, CI gate, local run, front-end.

**One week instead of two (6 evenings, 21 h):** Sprint 0 (10) plus RC-13a (2), RC-04b (2), RC-14 (3), RC-15 (2), RC-12 (1) and RC-07b (1) = 21. One act, articles only; refusal only when the verifier withholds everything; a 12-item gate, too small to support claims; no reranking, generation, container or Azure. Say so in the README.
