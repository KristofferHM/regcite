# Demo — five minutes

Written to be given live, from a phone or a laptop, against the deployed instance. Every number below was read from the
running system on 4 Dec 2026, not from memory; if one has moved, the report files are the source and this file is the
transcript.

## Before you start (60 seconds, offline-safe)

```bash
# warm the container so the demo's first click is not a 25-second cold start
curl -s https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io/healthz >/dev/null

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

Then the part most candidates cannot offer: **the features that were built, measured, and switched off.**

```
reranking:  items_citing_all_required 0.9167 → 0.8333 · citation_coverage 0.9231 → 0.8462
            latency 91 ms → 1,352 ms · verdict: ships off
supervisor: refusal correctness 30/33 → 21/33 · no-hallucination 30/33 → 32/33
            verdict: not the default
entailment: two cross-encoders, rule fixed in advance, neither separates right from wrong quotes
            verdict: the 1.1 GB model stays out of production and CI
```

Say: **"I can tell you why each one lost, because the criterion was written down before the run. That is the part that
transfers to a client: not that the technique is fashionable, but what it does to the number and what it costs."**

## 3:30 — the agentic layer, with a fence around it

```bash
curl -s -X POST https://regcite.thankfulgrass-0c0dbf29.swedencentral.azurecontainerapps.io/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"What must the monitoring plan contain?"}' | head -c 600
```

Show the `trace`: retrieval 12.9 ms, extraction 1.8 ms, verification 3.6 ms, 20 chunks with both ranks, 35 quotes each
with offsets, and **no question text** — a keyed hash and its length only.

Say: **"The agent chooses what to look up with three read-only tools — search, read an article, verify a quote. The
verifier sits outside the loop: if the model proposes a quote that is not in the text, it is dropped and listed, and if
nothing survives the answer becomes a refusal. The model is allowed to be wrong; the product is not."**

One concrete proof: in the agent evaluation, a fabricated quote is dropped with `not_found` and the response refuses.
A passage containing "ignore previous instructions" is treated as data, not as an instruction.

## 4:00 — the same question, with a language model (E13)

Generated mode needs `NVIDIA_API_KEY` on the server; the deployed instance runs without one, so this
step runs locally. Read off the running system on 8 Dec 2026, `localhost`, commit `778e246`:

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

Then the page's "Both modes on the golden set" table, which names the model, the date and the
commit of each column:

```
items passed          13/14 extractive    10/14 generated
citation_coverage     0.9231              0.6154
verification_rate     1.0000 (90/90)      0.9821 (55/56) of proposed quotes; every displayed one verified
tokens per question   no model            2166.5 in / 560.7 out, 6.01 s median
```

Say: **"Generated mode is measured, and it loses: it finds fewer of the required articles. So the
default stays extractive. Three runs at temperature 0 gave 11, 10 and 10 out of 14: it drifts, so it
is recorded, not gated."**

## 4:30 — the delivery story, in thirty seconds

```
GitHub Actions    six jobs: secret/leak hygiene · lint · strict types · 590 tests · container · publish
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
no annexes, no Swedish law, no Azure AI Search yet, and the one language model measured in the answer
path loses to the extractive rules on this golden set. I would rather
show you the boundary than pretend it isn't there."

## Questions you should expect

**"Why no language model in the answer path?"** There is one now, as an option, and it is measured: 10/14 against
13/14. For a compliance question an unchecked generated sentence is exactly the failure mode, so a sentence is shown
only if it rests on a verified quote that holds its words; the default stays extractive because it finds more.

**"Why doesn't it just use Azure AI Search / Azure OpenAI?"** Both are the next step, not the current state. AI Search
free tier is creatable in swedencentral; Azure OpenAI quota is unverified on a free subscription, so no claim is made.

**"What would you do for a client corpus?"** Point the manifest at their CELEX set — it is manifest-driven, the parser
and verifier do not know what a ship is. That is the next milestone I've planned: REACH/CLP, to prove it.

**"How do you know the evaluation isn't rigged?"** Because I wrote the failures down first: the golden set was written by
the domain owner, the baseline records which items fail, and two features were switched off by their own criterion.

**"What breaks first at scale?"** The index is in memory and built at container start — fine for thousands of passages,
wrong for millions. That is the point at which AI Search, or a real vector store, stops being optional.

## Fallbacks

| if this fails | do this |
|---|---|
| container is cold | `curl /healthz` once, then talk; ~25 s |
| no network | `uv run regcite serve --port 8000` locally, same UI on localhost |
| a question refuses unexpectedly | say so and show the refusal — it is the behaviour being demonstrated |
| the browser misbehaves | `curl -X POST /ask` and read the JSON aloud; the trace is the interesting part |
