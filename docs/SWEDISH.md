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

So, as the brief asked, **no flag ships.** There is no `--multilingual` on `ask`, `search`, `eval`
or `serve`, the image is unchanged, and English is the only path. What is committed is the
measurement, the two models pinned so that it can be run again, the Swedish set, and tests that
hold the finding. Swedish is **not solved, not even partly in what a user sees**. Retrieval is
partly better, and the answer path does not use it.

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

## What is not claimed

- The Swedish phrasings are the assistant's and unreviewed. A native speaker might phrase several
  differently, and retrieval for those would differ.
- 15 answerable items are few: a difference of one item is 0.067 of recall.
- Latency is wall clock on one laptop and moves between runs; every other number is deterministic.
- Nothing quoted is translated, here or anywhere: a translated quote cannot be verified against the
  pinned text.
