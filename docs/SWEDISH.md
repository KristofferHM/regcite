# Swedish questions (A2): asked in Swedish, cited in English

**The claim tested.** A Nordic compliance team asks in Swedish and gets an answer that quotes the
English act, verified, with its offsets, with no English required of the asker. Today the pipeline
is English on both sides: BM25 tokens and an English embedding model (`bge-small-en-v1.5`). Would a
multilingual dense model fix that, and at what cost?

**The finding: no, and not only because of the model.**

- **Retrieval gets partly better.** Of the 15 answerable Swedish questions, the shipped hybrid
  ranking with the English model puts 0.222 of the expected units in its first ten (MRR 0.103).
  The small multilingual model raises that to 0.300 (MRR 0.225), and the larger one, which does not
  fit the image, to 0.567 (MRR 0.369). English questions on the English model reach 0.744 (MRR
  0.713). Neither model closes the gap.
- **The answer path answers none of them.** With every model, all 15 answerable Swedish questions
  are refused as `out_of_scope` before any ranking is read. The extractive answerer decides on
  words, as it says of itself: (a) a question is outside the corpus if the acts use almost none of
  its content words, and (b) a passage supports an answer if it holds the question's words. Swedish
  words are in no English act, so (a) refuses. The 2 unanswerable items are "refused correctly" in
  Swedish only because everything is refused.
- **The swap costs English something.** English questions on the small multilingual model pass
  15/17 instead of 16/17 (mrv-09 is lost), and on the larger one 15/17 too.

So, as the brief asked, **no model flag ships.** There is no `--multilingual` on `ask`, `search`, `eval`
or `serve`, the image is unchanged, and English is the only path. What is committed is the
measurement, the two models pinned so that it can be run again, the Swedish set, and tests that
hold the finding. Swedish is **not solved, not even partly in what a user sees**. Retrieval is
partly better, and the answer path does not use it.

**A2b, below, takes the other road:** `--translate-question` has a language model translate the
question into English first, and leaves the English pipeline and its evidence untouched.

## What was measured

- **The questions.** [`corpus/golden-sv.yaml`](../corpus/golden-sv.yaml): the same 17 items as
  the English sets (the 14 of `golden-set.yaml`, the 3 of `golden-annex.yaml`), with the questions
  in plain Swedish and their cites copied unchanged. A test holds ids, order, `answerable` and cites
  equal to the English ones. They were machine-drafted by the assistant and are **not yet reviewed**
  by the owner or a native speaker: phrasings, not authority. Where the Swedish texts of the acts
  have their own term, it is used (övervakningsplan, utsläppsrapport, kontrollör, fartyg vid kaj,
  bilaga, moderniseringsfonden).
- **Six configurations on the same 17 items.** English or Swedish questions, on the English model,
  the small multilingual model, or the larger one. The 3 annex items are measured with the annex
  tables indexed, as in English.
- **Retrieval** is measured as the [ablation](ABLATION.md) measures it: each question is searched
  by the answer path's own query, in the acts it names, and recall@5, recall@10 and MRR are over
  the expected units of the 15 answerable items. For a Swedish question the answer path refuses
  before searching, so the question itself is the query. BM25 stays English in every
  configuration: no Swedish lexical match is attempted, and no Swedish word matches anything in it.
  For a Swedish question the dense half carries the query alone, except for names both languages
  write the same way, such as MRV, ETS and FuelEU.
- **The answer path** is `evaluate` on the shipped extractive answerer over that hybrid ranking:
  items passed, citation coverage and refusal accuracy as [EVALUATION.md](EVALUATION.md) defines
  them, and wall-clock time per question.
- **The record** is [`corpus/swedish.json`](../corpus/swedish.json), made by
  `uv run python scripts/swedish.py --run` on a clean checkout; the tables below are written from it
  by `uv run python scripts/swedish.py`, and a test fails if they differ. Offline: no network, no key.

## The tables

<!-- swedish:begin -->

Measured 2026-12-16 at commit `c3d4d07dc253`, offline, on one laptop CPU (latency moves between runs; every other number is deterministic). Record: `corpus/swedish.json`. 17 items: 15 answerable, 2 unanswerable.

**1. The models.**

| model | revision | dimension | reads at most | on disk | load | first embedding of the corpus |
|---|---|---|---|---|---|---|
| `BAAI/bge-small-en-v1.5` (ONNX: `Qdrant/bge-small-en-v1.5-onnx-Q`) | `aa8f8b060edb` | 384 | 512 tokens | 67 MB | 2.49 s | 86 s |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (ONNX: `Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q`) | `faf4aa422582` | 384 | 128 tokens | 252 MB | 6.57 s | 106 s |
| `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` (ONNX: `Xenova/paraphrase-multilingual-mpnet-base-v2`) | `e5d116277351` | 768 | 512 tokens | 1127 MB | 21.15 s | 444 s |

**2. Retrieval: hybrid (BM25 + dense, RRF), the shipped ranking.**

| configuration | recall@5 | recall@10 | MRR | ms per question, median / p95 |
|---|---|---|---|---|
| English questions, English model (shipped) | 0.744 | 0.744 | 0.713 | 62.0 / 109.0 |
| Swedish questions, English model | 0.022 | 0.222 | 0.103 | 60.1 / 134.4 |
| Swedish questions, multilingual model | 0.189 | 0.300 | 0.225 | 33.0 / 137.6 |
| English questions, multilingual model | 0.611 | 0.767 | 0.624 | 93.3 / 128.4 |
| Swedish questions, larger multilingual model (not shippable) | 0.233 | 0.567 | 0.369 | 111.2 / 226.1 |
| English questions, larger multilingual model (not shippable) | 0.711 | 0.744 | 0.643 | 124.0 / 201.5 |

**3. Retrieval: the dense model alone.**

| configuration | recall@5 | recall@10 | MRR | ms per question, median / p95 |
|---|---|---|---|---|
| English questions, English model (shipped) | 0.611 | 0.711 | 0.611 | 25.5 / 130.5 |
| Swedish questions, English model | 0.022 | 0.089 | 0.090 | 45.6 / 120.3 |
| Swedish questions, multilingual model | 0.156 | 0.300 | 0.166 | 23.9 / 128.3 |
| English questions, multilingual model | 0.289 | 0.433 | 0.229 | 34.6 / 50.0 |
| Swedish questions, larger multilingual model (not shippable) | 0.233 | 0.433 | 0.307 | 84.4 / 131.7 |
| English questions, larger multilingual model (not shippable) | 0.444 | 0.478 | 0.431 | 82.8 / 155.2 |

**4. The full extractive answer path on that ranking.**

| configuration | items passed | citation coverage | refusal accuracy | quotes verified | ms per question, median / p95 |
|---|---|---|---|---|---|
| English questions, English model (shipped) | 16/17 | 15/16 (0.938) | 16/17 (0.941) | 94/94 (1.000) | 140.3 / 303.8 |
| Swedish questions, English model | 2/17 | 0/16 (0.000) | 2/17 (0.118) | 0/0 | 17.0 / 225.0 |
| Swedish questions, multilingual model | 2/17 | 0/16 (0.000) | 2/17 (0.118) | 0/0 | 47.2 / 335.2 |
| English questions, multilingual model | 15/17 | 14/16 (0.875) | 16/17 (0.941) | 93/93 (1.000) | 201.3 / 368.8 |
| Swedish questions, larger multilingual model (not shippable) | 2/17 | 0/16 (0.000) | 2/17 (0.118) | 0/0 | 22.4 / 277.2 |
| English questions, larger multilingual model (not shippable) | 15/17 | 14/16 (0.875) | 16/17 (0.941) | 95/95 (1.000) | 216.6 / 396.8 |

**Per item:** the rank of the first required unit in the hybrid ranking, and what the answer path did (P passed, F failed; refusals by reason).

| item | English questions, English model (shipped) | Swedish questions, English model | Swedish questions, multilingual model | English questions, multilingual model | Swedish questions, larger multilingual model (not shippable) | English questions, larger multilingual model (not shippable) |
|---|---|---|---|---|---|---|
| mrv-01 | 4; P | not ranked; F, refused (out_of_scope) | 10; F, refused (out_of_scope) | 5; P | 17; F, refused (out_of_scope) | 5; P |
| mrv-02 | 1; P | not ranked; F, refused (out_of_scope) | 27; F, refused (out_of_scope) | 2; P | 13; F, refused (out_of_scope) | 2; P |
| mrv-03 | 1; P | not ranked; F, refused (out_of_scope) | 5; F, refused (out_of_scope) | 1; P | 1; F, refused (out_of_scope) | 1; P |
| mrv-04 | 2; P | not ranked; F, refused (out_of_scope) | 13; F, refused (out_of_scope) | 1; P | 22; F, refused (out_of_scope) | 1; P |
| mrv-05 | 1; P | not ranked; F, refused (out_of_scope) | not ranked; F, refused (out_of_scope) | 10; P | 46; F, refused (out_of_scope) | 3; P |
| mrv-06 | 1; P | not ranked; F, refused (out_of_scope) | 1; F, refused (out_of_scope) | 1; P | 1; F, refused (out_of_scope) | 1; P |
| mrv-07 | 14; P | not ranked; F, refused (out_of_scope) | 8; F, refused (out_of_scope) | 5; P | 2; F, refused (out_of_scope) | 12; P |
| mrv-08 | 2; P | not ranked; F, refused (out_of_scope) | 18; F, refused (out_of_scope) | 2; P | 10; F, refused (out_of_scope) | 1; P |
| mrv-09 | 5; P | not ranked; F, refused (out_of_scope) | not ranked; F, refused (out_of_scope) | 32; F | 71; F, refused (out_of_scope) | 34; F |
| mrv-10 | 1; P | 86; F, refused (out_of_scope) | 3; F, refused (out_of_scope) | 2; P | 4; F, refused (out_of_scope) | 4; P |
| mrv-11 | 41; F, refused (insufficient_evidence) | not ranked; F, refused (out_of_scope) | 86; F, refused (out_of_scope) | 11; F, refused (insufficient_evidence) | 55; F, refused (out_of_scope) | 14; F, refused (insufficient_evidence) |
| mrv-12 | 94; P | 48; F, refused (out_of_scope) | not ranked; F, refused (out_of_scope) | 105; P | not ranked; F, refused (out_of_scope) | 102; P |
| out-01 | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) |
| out-02 | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) | -; P, refused (out_of_scope) |
| annex-01 | 1; P | 7; F, refused (out_of_scope) | 48; F, refused (out_of_scope) | 1; P | 7; F, refused (out_of_scope) | 1; P |
| annex-02 | 1; P | 6; F, refused (insufficient_evidence) | 22; F, refused (insufficient_evidence) | 1; P | 10; F, refused (insufficient_evidence) | 1; P |
| annex-03 | 1; P | 6; F, refused (out_of_scope) | 55; F, refused (out_of_scope) | 1; P | 6; F, refused (out_of_scope) | 2; P |

<!-- swedish:end -->

## The models, and why not a third

[ADR 0003](adr/0003-embeddings.md) rejected a multilingual model because the corpus is English. A2
asks about the questions, not the corpus. fastembed is pinned at 0.9.1, and this is what it offers
for many languages:

| model (fastembed 0.9.1) | size | reads | outcome |
|---|---|---|---|
| `paraphrase-multilingual-MiniLM-L12-v2` | 0.22 GB | 128 tokens | **measured**: the one that would fit the image |
| `paraphrase-multilingual-mpnet-base-v2` | 1.0 GB | 512 tokens | **measured, not shippable**: 1.1 GB on disk, and the slowest to embed the corpus (table 1); the container has 1 GiB of memory |
| `multilingual-e5-large`, `Qwen3-Embedding-0.6B`, `embeddinggemma-300m` | 1.2 to 2.4 GB | | not measured: larger still |
| `multilingual-e5-small`, `bge-m3` | | | not offered by fastembed 0.9.1 |

Both measured models are pinned as the English one is: by repository commit, every file by SHA-256,
checked at download and at every load, never downloaded on a query (`src/regcite/model.py`,
`DenseModel`). `scripts/fetch_model.py --multilingual` and `--multilingual-large` fetch them; CI
fetches the small one for its tests and not the large one. Both are Apache-2.0. Neither prefixes a
query. The small model reads only the first 128 tokens of a passage, so a long article paragraph is
embedded by its opening; the larger model reads 512, and the gain from it is the measure of what
those tokens and its size are worth.

## What would close the gap

The retrieval gap narrows with a larger model. The answer gap does not move at all, because the
answer path decides scope and support on English words. Three ways forward, none built:

1. **Translate the question, never the evidence.** A model turns the Swedish question into English;
   the English pipeline runs unchanged, and every quote is the act's English text, verified at its
   offsets. The translation is shown beside the answer so the asker can see what was searched for.
   This keeps every guarantee. It adds a model call before retrieval, and a mistranslated question
   gets a correct answer to the wrong question, which the asker has to be able to see.
2. **Generated mode with multilingual retrieval.** The model reads English passages and writes
   English sentences, each held by a verified quote. Today generated mode is gated by the extractive
   scope check, so it refuses too; it would need its own scope rule.
3. **A Swedish scope and support check.** Swedish word lists and stemming beside the English ones.
   This is the most work, and the least general: every language again.

The first is the one I would build: it is small, it keeps the verifier's guarantee whole, and it
makes the language question one of translation quality, which can be shown to the asker and tested.

It is built: see [A2b](#translated-first-a2b---translate-question) below.

## Translated first (A2b): `--translate-question`

The first way forward above is built. **What ships** is one flag, off by default:
`--translate-question` on `ask`, `eval` and `serve` (`REGCITE_TRANSLATE_QUESTION=on` sets the
server's default, for a container). The configured language model (`REGCITE_LLM_PROVIDER`) turns
the question into English before anything else happens; retrieval, the extractive answerer,
generated mode, the verifier and every refusal then run on that English exactly as they do for a
question typed in English. The acts are never sent to the translator and nothing quoted is
translated. With no configured model the flag is an error that says what to set, never a silent
skip; a translation that fails, or that comes back empty or longer than any question, answers
nothing rather than the untranslated question (HTTP 502 on the server).

**The translation is always shown, refusals included.** `ask` prints "Asked:" and "Searched for
and answered as (machine translation by …):" above the answer; `--json` and `POST /ask` return a
`translation` object beside `answer`; the page offers a checkbox (only on a server started with the
flag, never ticked by default) and shows the asked and the searched-for question above the answer.
A trace records the translation's model, time and tokens, and its text only under
`--log-questions`, as for the question itself. `eval --translate-question` is extractive only,
lists every translation under its report, and is never gated nor written as a baseline: a model's
translation drifts between runs.

**The system prompt**, verbatim (`src/regcite/translate.py`):

> You translate a question about EU law into English, so that it can be searched for in the English text of the acts. Reply with the English question only: do not answer it, explain it or add anything. Keep the names and numbers of acts, articles, annexes and tables as they are. Use the terms the English text of EU legislation uses. If the question is already in English, reply with it unchanged.

**Measured** on the same 17 Swedish items as above, on the shipped extractive path, by a real
model. A dry run with a perfect translator (each Swedish question replaced by its English item)
reproduces the English results exactly, 16/17 with the same item failing; so any difference below
is the translation's, and the table says where it is.

<!-- translate:begin -->
<!-- translate:end -->

### What translation does not fix

- **A mistranslated question gets a correct answer to the wrong question.** The verifier proves
  every quote is the act's text at its offsets; it cannot prove the English question is the one the
  asker meant. Only the asker can, by reading the translation, which is why it is never hidden.
- **The evidence is still English.** The asker no longer has to write English; they still read
  it. Every quote is the act's English text, by design: a translated quote could not be verified.
- **The English path's limits stay.** At best the Swedish questions do as well as the English ones:
  16/17, not 17/17. Whatever the extractive answerer misses in English it misses translated too.
- **It costs a model call before retrieval**: latency, tokens, and a dependency on the provider
  for a question that otherwise needs none. When the provider is down, a translated question gets
  no answer.
- **The question leaves the server.** With the flag, the text of the question is sent to the model
  provider (Azure OpenAI here), as it already is in generated mode. Extractive mode without the flag
  sends nothing anywhere.
- **One run, one model.** The translations are what one model said on one day; another run can
  word them differently. They are committed so that each can be judged, and nothing gates on them.
- **The Swedish questions are still unreviewed** (above), and no other language was measured.

## What is not claimed

- The Swedish phrasings are the assistant's and unreviewed. A native speaker might phrase several
  differently, and retrieval for those would differ.
- 15 answerable items are few: a difference of one item is 0.067 of recall.
- Latency is wall clock on one laptop and moves between runs; every other number is deterministic.
- Nothing quoted is translated, here or anywhere: a translated quote cannot be verified against the
  pinned text.
