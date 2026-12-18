# Demo — five minutes

Written to be given live, from a phone or a laptop, against the deployed instance. Every number below was read from the
running system on 4 Dec 2026, not from memory; if one has moved, the report files are the source and this file is the
transcript. Rehearsed and timed on 12 Dec 2026: [the timing table](#timing-rehearsed-12-dec-2026) is at the end, and the
cuts it forced are marked **(cut)**.

## Before you start (60 seconds, offline-safe)

> **Cold start.** The app scales to zero. The first request after a quiet spell waits for a container to start:
> **30.7 s** measured on 12 Dec 2026 (`/healthz`, cold), against **0.25 s** warm. Earlier notes said 20 to 25 s; plan
> for 30. Thirty seconds of blank page is a tenth of the demo with nothing to show, so warm the app **a few minutes
> before you start**, not an hour before: Container Apps scales back to zero after its default cool-down (this
> repository does not set one). If the warm-up curl takes more than a second, it was cold; it is warm now. If the
> first click still hangs, say "it is starting a container, which is what scale-to-zero costs" and switch to the
> local run below rather than wait in silence.

```bash
# warm the container: cold, this takes about 30 s; warm, a quarter of a second
curl -s -o /dev/null -w '%{time_total}s\n' https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io/healthz

# have the two reports open in tabs, they are the evidence for minute 3
open docs/EVALUATION.md docs/AGENT-EVAL.md
```

If the network is gone: the whole thing runs locally with no Azure account —
`uv run regcite serve --port 8000`, or `uv run regcite ask "…"` in a terminal. Say that out loud; it is a selling point,
not an apology.

## 0:00 — the problem, in one sentence

"Ask a shipping company what the MRV regulation requires in a monitoring plan and you get a confident paragraph with
article numbers that are sometimes right. The expensive failure is not a wrong answer — it is a plausible one nobody
checks. RegCite answers with a quote you can point at, or it refuses."

Do not explain the architecture yet.

## 0:30 — the answer, with the receipt

Type into the page at https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io:

> What must the monitoring plan contain?

It returns **35 quotes, 35 verified**, each with its CELEX number, article path and character range:

```
[1] MRV Regulation (EU) 2015/757, article 6(3)
"The monitoring plan shall consist of a complete and transparent documentation of the monitoring method …"
CELEX 32015R0757 (02015R0757-20250101), characters 12937-13116 of the normalised text
```

The sentence to say: **"Those are character offsets into a pinned file whose SHA-256 is checked at build. Anyone can
verify this quote by slicing that file — that is the difference between a citation and a decoration."**

## 1:30 — the refusal, which is the product

Ask:

> How much is an EU allowance going to cost in 2026?

```
Refused: out of scope
The question asks for a price or a cost, which RegCite does not give.
Searched: 32003L0087 (02003L0087-20240301), 32015R0757 (02015R0757-20250101), 32023R1805 (original), articles only.
```

Say: **"A refusal is a result. It names what it searched, so a user can tell the difference between 'the regulation
doesn't say' and 'we didn't load that document' — and it never fills the gap with a guess."**

This is also where you say the honest limitation: annexes and tables are not indexed, so a question that needs an annex
is refused rather than half-answered.

## 2:15 — the numbers, and the ones that are negative

Open the evaluation report. Two lines matter:

```
13/14 items passed · Retrieval: hybrid · No language model
verification_rate 1.0000 (90/90)   — no unverified quote has ever been displayed
```

Then the part most candidates cannot offer: **the features that were built, measured, and switched off.** Read the
reranking lines; name the other two in a phrase. **(cut: the supervisor and entailment lines stay on screen for
questions but are no longer read aloud.)**

```
reranking:  items_citing_all_required 0.9167 → 0.8333 · citation_coverage 0.9231 → 0.8462
            latency 91 ms → 1,352 ms · verdict: ships off
supervisor: refusal correctness 30/33 → 21/33 · no-hallucination 30/33 → 32/33
            verdict: not the default
entailment: two cross-encoders, rule fixed in advance, neither separates right from wrong quotes
            verdict: the 1.1 GB model stays out of production and CI
```

"The supervisor graph and an entailment check went the same way."

Say: **"I can tell you why each one lost, because the criterion was written down before the run. That is the part that
transfers to a client: not that the technique is fashionable, but what it does to the number and what it costs."**

## 3:30 — the agentic layer, with a fence around it

```bash
curl -s -X POST https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"What must the monitoring plan contain?"}' | head -c 600
```

Show the `trace`: retrieval 12.9 ms, extraction 1.8 ms, verification 3.6 ms, 20 chunks with both ranks, 35 quotes each
with offsets, and **no question text** — a keyed hash and its length only. (On 12 Dec 2026 the same request gave
retrieval 11.8 ms, extraction 1.2 ms, verification 4.1 ms, total 17.1 ms, 35 quotes: the timings move from run to run.)

Say: **"The agent chooses what to look up with three read-only tools — search, read an article, verify a quote. The
verifier sits outside the loop: if the model proposes a quote that is not in the text, it is dropped and listed, and if
nothing survives the answer becomes a refusal. The model is allowed to be wrong; the product is not."**

**(cut, keep for questions)** One concrete proof: in the agent evaluation, a fabricated quote is dropped with
`not_found` and the response refuses. A passage containing "ignore previous instructions" is treated as data, not as an
instruction.

## 4:00 — the same question, with a language model

**(cut: the live generated-mode call, for time.)** Since 12 Dec 2026 the deployed instance answers in generated mode
through `azure:chat` ([DEPLOYED.md](docs/DEPLOYED.md)), but this minute ran at two and a half times its thirty seconds.
Scroll the page to **Both modes on the golden set** (`#modes`). It reads the committed records, one column each, newest
first, each naming its provider, model, date and commit; the live page shows both columns:

```
                      extractive          Azure OpenAI, deployment chat       NVIDIA, nemotron-3.5-lightning-30b-a3b
                      (no model)          measured 2026-12-10, 0f09216d1abe   measured 2026-12-08, 7dc6184860c6
items passed          13/14               10/14                               10/14
citation_coverage     0.9231 (12/13)      0.6923 (9/13)                       0.6154 (8/13)
verification_rate     1.0000 (90/90)      0.9730 (36/37)                      0.9821 (55/56)
refusal_accuracy      0.9286 (13/14)      1.0000 (14/14)                      0.9286 (13/14)
tokens per question   no model            2051.8 in / 311.2 out               2166.5 in / 560.7 out
seconds, median       -                   3.17                                6.01
```

Say: **"The model writes the sentences; it does not get to decide what is true. Each sentence must rest on a quote that
verifies and contain its words, or it is dropped and counted. Two providers, same verdict: it finds fewer of the
required articles, so the default stays extractive."**

The verification rate is of *proposed* quotes; every displayed one verified. If asked for a live run, the transcript
of the one read off a running server is below, [off the clock](#off-the-clock-the-generated-run-of-8-dec-2026).

## 4:30 — the delivery story, in fifteen seconds

**(cut: the block is no longer read aloud.)** Say one sentence: **"CI gates every merge, the container runs read-only
with no network, and the deploy is OIDC with no stored cloud secret, deployed by digest."** Leave this on screen for
questions:

```
GitHub Actions    six jobs: secret/leak hygiene · lint · strict types · 1,126 tests (docs/runs/checks-2026-12-17.md) · container · publish
container         built in CI (no local Docker), run with --network none --read-only, non-root 10001,
                  refuses to start without its corpus
Azure             Container Apps, scale-to-zero, one replica max, budget alerts at 50/80/100
                  deploy is `gh workflow run deploy.yml`: OIDC, no stored cloud secret, image
                  built in the registry, deployed by digest, smoke-tested before the run is
                  allowed to go green; teardown deletes exactly one tagged group
```

## 5:00 — close

"Everything on screen is a number I can reproduce: the corpus is pinned by hash, the tests gate the merge, the
evaluation gates the baseline, and the deployment is a pinned image digest. What is **not** built is equally clear —
annexes only behind a flag, Swedish only by translating the question, an Azure AI Search adapter that is not yet
measured and not what runs here, and both language models measured in the answer path lose to the extractive rules on this golden set. I would rather
show you the boundary than pretend it isn't there."

## Questions you should expect

**"Why no language model in the answer path?"** There is one now, as an option, and it is measured: 10/14 against
13/14. For a compliance question an unchecked generated sentence is exactly the failure mode, so a sentence is shown
only if it rests on a verified quote that holds its words; the default stays extractive because it finds more.

**"Why doesn't it just use Azure AI Search / Azure OpenAI?"** Azure OpenAI is used: generated mode is measured on the
`chat` deployment and answers live through it. The live index is in memory. An AI Search adapter exists
([ADR 0012](docs/adr/0012-retriever-seam.md)), tested against a fake of its API and not yet measured on the real
service ([NEXT.md](docs/NEXT.md)).

**"What would you do for a client corpus?"** Point the manifest at their CELEX set — it is manifest-driven, the parser
and verifier do not know what a ship is. The `reach` profile (REACH and CLP) loads and answers to show it; it has no
golden set yet, so its quality is unmeasured.

**"How do you know the evaluation isn't rigged?"** Because I wrote the failures down first: the golden set was written by
the domain owner, the baseline records which items fail, and two features were switched off by their own criterion.

**"What breaks first at scale?"** The index is in memory and built at container start — fine for thousands of passages,
wrong for millions. That is the point at which AI Search, or a real vector store, stops being optional.

## Off the clock: the generated run of 8 Dec 2026

Not part of the five minutes: the transcript of the one generated-mode run read off a running server.

Generated mode needs a model key on the server; the deployed instance had none then, so this step ran
locally. Read off the running system on 8 Dec 2026, `localhost`, commit `778e246`:

```bash
REGCITE_LLM_PROVIDER=nvidia NVIDIA_API_KEY=... uv run regcite serve --port 9013
# prints: Generated mode: on, model nvidia:nvidia/nemotron-3.5-lightning-30b-a3b.
curl -s -X POST http://127.0.0.1:9013/ask -H 'Content-Type: application/json' \
  -d '{"question":"What happens when a monitoring plan is found not to conform?","mode":"generated"}'
```

The model proposed **8 sentences; 6 were shown, 2 dropped** because their own quotes did not hold
their words. The 6 rest on 6 quotes, all verified: FuelEU Articles 11(1) (twice), 11(2), 11(3), MRV
13(1) and MRV 7(4), each with its offsets, such as `32023R1805 article 11(1), characters 95951-96218`.
Trace: model 10,304 ms of 10,404 ms total, retrieval 81 ms, verification 12 ms; 1,429 tokens in, 972
out; 20 passages given. The same question in extractive mode: 3 quotes in 92 ms, no model.

Say: **"The model writes the sentences; it does not get to decide what is true. Each sentence must
rest on a quote that verifies against the pinned text and contain its words, or it is dropped and
counted. Before I added that last check, the model copied a FuelEU sentence under an MRV quote. The
quote verified. The sentence was still wrong. That is why the check exists."**

The page's table as it stood then, NVIDIA only (it now shows the Azure record beside it, above):

```
items passed          13/14 extractive    10/14 generated
citation_coverage     0.9231              0.6154
verification_rate     1.0000 (90/90)      0.9821 (55/56) of proposed quotes; every displayed one verified
tokens per question   no model            2166.5 in / 560.7 out, 6.01 s median
```

Say: **"Generated mode is measured, and it loses: it finds fewer of the required articles. So the
default stays extractive. Three runs at temperature 0 gave 11, 10 and 10 out of 14: it drifts, so it
is recorded, not gated."**

## Fallbacks

| if this fails | do this |
|---|---|
| container is cold | `curl /healthz` once, then talk; ~30 s (30.7 s measured 12 Dec); if the page is already hanging on screen, switch to the local run |
| no network | `uv run regcite serve --port 8000` locally, same UI on localhost |
| a question refuses unexpectedly | say so and show the refusal — it is the behaviour being demonstrated |
| the browser misbehaves | `curl -X POST /ask` and read the JSON aloud; the trace is the interesting part |

## Timing, rehearsed 12 Dec 2026

Machine time was measured: the live app at the URL above (commit `24c6f70`, read from `X-RegCite-Commit`), the local
run in a fresh clone. Speaking time is an estimate, not a recording: the scripted lines' words at 150 words a minute,
plus the time to type, scroll and read a block off the screen. Rehearse it aloud once with a stopwatch before giving it.

| Step | Machine, measured | Speaking and showing | As written | After the cuts |
|---|---|---|---|---|
| Before you start (outside the five minutes) | `/healthz` cold **30.7 s**, warm 0.25 s | - | - | - |
| 0:00 the problem | - | 54 words | 25 s | 25 s |
| 0:30 the answer | page, question 1: 0.45 s, 35 verified quotes | type, 50 words, read one quote | 55 s | 55 s |
| 1:30 the refusal | page, question 2: 0.21 s, refused out of scope | type, 38 words, the annex limit | 45 s | 45 s |
| 2:15 the numbers | local file | two lines, three blocks read, 43 words | 60 s | 45 s |
| 3:30 the agentic layer | `POST /ask`: 0.24 s | the trace, 62 words, the proof | 50 s | 40 s |
| 4:00 generated mode | **cannot run**: no key on the server, none on a demo laptop | 107 words, the table | 75 s | 30 s |
| 4:30 delivery | - | the block read aloud | 30 s | 15 s |
| 5:00 close | - | 75 words | 30 s | 30 s |
| **Total** | **0.9 s** of waiting on the system, warm | | **6:10** | **4:45** |

The table is the state at the rehearsal: the 4:00 row's "no key on the server" was true then and is not now, since
generated mode went live through `azure:chat` later the same day ([DEPLOYED.md](docs/DEPLOYED.md)).

The slowest step is the one before the demo: a **cold start of 30.7 s** if the app was not warmed. Warm, the system
never makes the audience wait half a second. The slowest spoken step was generated mode, at two and a half times its
thirty seconds; it is cut to the page's table, which at the rehearsal also removed the only step that needed a secret.

Local fallback, measured in the fresh clone ([STRANGER-TEST.md](docs/STRANGER-TEST.md)): `uv run regcite serve`
answered `/healthz` 9.4 s after start with the vectors already cached, and a question in 0.5 s. With no cached vectors
the first start embeds every passage first: the cold `regcite eval` that did so took 159 s, so build them before the
demo, not during it.
