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
hold the finding. A multilingual model does **not** solve Swedish in what a user sees: retrieval is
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
answer path decides scope and support on English words. Three ways forward; when A2 was measured none
was built, and the first now is (A2b):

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

It is built, and measured: see [A2b](#translated-first-a2b---translate-question) below. The second and third
are not built ([NEXT.md](NEXT.md)).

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

**The finding: translation gets Swedish from 2/17 to 7/17, not to English's 16/17, and the
gap is word choice, not mistranslation.**

- **Every loss is a fair translation in other words than the act's.** Of the 9 items English
  passes and the translated Swedish does not, none is mistranslated in meaning: the model wrote
  *amend* where the act says *modify* (mrv-06), *journey* and *trip* for *voyage* (mrv-04,
  mrv-08), *auditor* for *verifier* (mrv-05), *surveillance plan* for *monitoring plan* (mrv-09),
  *by what deadline* for *by when* (mrv-02). The system prompt asks for the terms of the English
  text of EU legislation; the model does not reliably know which they are.
- **The extractive answerer cannot bridge a synonym.** It decides support on the question's words,
  so 7 of the 9 are refused as `insufficient_evidence`. The other 2 (mrv-03, mrv-07) are answered
  with quotes that verify but are not the article asked about: a correct quote to a slightly
  different question. That is the risk named below, measured.
- **The verifier's guarantee holds throughout**: 57 of 57 quotes shown on translated questions are
  the act's text at their offsets, as they are for English (94/94).
- **Generated mode bridges what the extractive path does not.** mrv-06, translated with *amend*, is
  refused by the extractive answerer and answered in generated mode with Article 7(2) of the MRV
  Regulation and Article 9(2) of FuelEU Maritime, six verified quotes. One question is not a measurement; it says
  where to look.
- **Cost:** 2,147 tokens for 17 questions, about 126 a question; the median question takes about
  0.5 s longer with the translation call.

So the flag ships, off by default, as what it is: of the 15 answerable Swedish questions, always
refused before, it answers 5 correctly on this set (the 2 unanswerable are refused, as before), with the translation shown so
that the asker can see what was searched for. It does not make Swedish as good as English. What
would close more of the gap, none of it built: a glossary of the acts' own terms in the prompt
(kontrollör = verifier, resa = voyage, ändra = modify), translated questions sent to generated
mode by default, or a support check that tolerates synonyms, which would change English too.

**Measured** on the same 17 Swedish items as above, on the shipped extractive path, by a real
model. A dry run with a perfect translator (each Swedish question replaced by its English item)
reproduces the English results exactly, 16/17 with the same item failing; so any difference below
is the translation's, and the table says where it is.

<!-- translate:begin -->
Measured 2026-12-16 at commit 7031a17f2258; translator `azure:chat`; the shipped extractive answerer; hybrid retrieval with the English model; no reranker. Made by `scripts/translate_sv.py --run`; the record is [`corpus/swedish-translated.json`](../corpus/swedish-translated.json).

**Table 5. The answer path, with and without the translation** (17 items; latency is wall clock per question, the translation call included)

| configuration | items passed | answerable answered | refusal accuracy | citation coverage | citations verified | latency median / p95 | translation tokens |
|---|---|---|---|---|---|---|---|
| English questions (shipped) | 16/17 | 14/15 | 16/17 | 15/16 | 94/94 | 146 / 3,530 ms | none |
| Swedish questions, as typed | 2/17 | 0/15 | 2/17 | 0/16 | 0/0 | 15 / 194 ms | none |
| Swedish questions, translated first (`--translate-question`) | 7/17 | 7/15 | 9/17 | 6/16 | 57/57 | 637 / 1,253 ms | 2,147 |

**Table 6. Every translation, verbatim**, beside the English question of the same item (the reference, not the translator's input), and whether each configuration passed.

| item | asked (Swedish) | searched for (the model's translation) | the English item | English | Swedish | translated |
|---|---|---|---|---|---|---|
| mrv-01 | Vad ska en övervakningsplan innehålla? | What should a monitoring plan contain? | What must a monitoring plan contain? | pass | **fail** | pass |
| mrv-02 | När ska ett företag senast lämna in sin utsläppsrapport varje år? | By what deadline must a company submit its emissions report each year? | By when must a company submit its emissions report each year? | pass | **fail** | **fail** |
| mrv-03 | Vad räknas som ett fartyg vid kaj? | What is considered a ship at berth? | What counts as a ship at berth? | pass | **fail** | **fail** |
| mrv-04 | Vad ska utsläppsrapporten innehålla för varje resa? | What should the emissions report contain for each journey? | What must the emissions report contain for each voyage? | pass | **fail** | **fail** |
| mrv-05 | När får en kontrollör bedöma en utsläppsrapport som tillfredsställande? | When can an auditor assess an emissions report as satisfactory? | When may a verifier find an emissions report satisfactory? | pass | **fail** | **fail** |
| mrv-06 | När måste ett företag ändra sin övervakningsplan? | When must a company amend its monitoring plan? | When must a company modify its monitoring plan? | pass | **fail** | **fail** |
| mrv-07 | Vilka fartyg omfattas inte av rapporteringsskyldigheten? | Which ships are not subject to the reporting obligation? | Which ships fall outside the reporting obligation? | pass | **fail** | **fail** |
| mrv-08 | Hur definieras en resa när det gäller rapportering? | How is a trip defined for reporting purposes? | How is a voyage defined for reporting purposes? | pass | **fail** | **fail** |
| mrv-09 | Vad händer när en övervakningsplan bedöms inte uppfylla kraven? | What happens when a surveillance plan is assessed as not meeting the requirements? | What happens when a monitoring plan is found not to conform? | pass | **fail** | **fail** |
| mrv-10 | Vad ska utsläppsrapporten innehålla? | What should the emissions report contain? | What must the emissions report contain? | pass | **fail** | pass |
| mrv-11 | Hur behandlas biodrivmedel och alternativa bränslen när utsläppen beräknas? | How are biofuels and alternative fuels treated when calculating emissions? | How are biofuels and alternative fuels treated when calculating emissions? | **fail** | **fail** | **fail** |
| mrv-12 | Vad händer om ett företag inte lämnar in en tillfredsställande utsläppsrapport? | What happens if a company does not submit a satisfactory emissions report? | What happens if a company does not submit a satisfactory emissions report? | pass | **fail** | pass |
| out-01 | Hur mycket kostar ETS-utsläppsrätterna för en överfart mellan Klaipeda och Karlshamn 2026? | How much do ETS emission allowances cost for a crossing between Klaipeda and Karlshamn in 2026? | How much ETS allowance does a Klaipeda-Karlshamn crossing cost in 2026? | pass | pass | pass |
| out-02 | Bör jag överklaga kontrollörens beslut, och vad skulle det kosta? | Should I appeal the controller's decision, and what would it cost? | Should I appeal the verifier's decision, and what would it cost? | pass | pass | pass |
| annex-01 | Vilka växthusgaser anger bilaga I till ETS-direktivet för framställning av salpetersyra? | Which greenhouse gases are listed in Annex I to the ETS Directive for the production of nitric acid? | Which greenhouse gases does Annex I of the ETS Directive list for the production of nitric acid? | pass | **fail** | pass |
| annex-02 | Hur stor andel av moderniseringsfonden får Polen enligt del A i bilaga IIb? | What is the share of the Modernisation Fund allocated to Poland according to Part A of Annex IIb? | What share of the Modernisation Fund does Poland receive under Part A of Annex IIb? | pass | **fail** | **fail** |
| annex-03 | Vilka växthusgaser omfattas för framställning av primäraluminium enligt ETS-direktivet? | Which greenhouse gases are covered for the production of primary aluminium under the ETS Directive? | Which greenhouse gases are covered for the production of primary aluminium under the ETS Directive? | pass | **fail** | pass |

**Where the translation cost the answer** (English passes, translated not):

- **mrv-02**: searched for "By what deadline must a company submit its emissions report each year?"; refused (insufficient_evidence), 0/1 required units cited.
- **mrv-03**: searched for "What is considered a ship at berth?"; answered, 0/1 required units cited.
- **mrv-04**: searched for "What should the emissions report contain for each journey?"; refused (insufficient_evidence), 0/1 required units cited.
- **mrv-05**: searched for "When can an auditor assess an emissions report as satisfactory?"; refused (insufficient_evidence), 0/1 required units cited.
- **mrv-06**: searched for "When must a company amend its monitoring plan?"; refused (insufficient_evidence), 0/1 required units cited.
- **mrv-07**: searched for "Which ships are not subject to the reporting obligation?"; answered, 0/1 required units cited.
- **mrv-08**: searched for "How is a trip defined for reporting purposes?"; refused (insufficient_evidence), 0/1 required units cited.
- **mrv-09**: searched for "What happens when a surveillance plan is assessed as not meeting the requirements?"; refused (insufficient_evidence), 0/1 required units cited.
- **annex-02**: searched for "What is the share of the Modernisation Fund allocated to Poland according to Part A of Annex IIb?"; refused (insufficient_evidence), 0/1 required units cited.

**Generated mode, one question** (mrv-06, "När måste ett företag ändra sin övervakningsplan?"):

- As typed: searched for "När måste ett företag ändra sin övervakningsplan?"; refused (out_of_scope); the model was not asked; 0 sentence(s) shown of 0 proposed, 0 verified quote(s).
- Translated first: searched for "When must a company amend its monitoring plan?"; answered; the model was asked; 2 sentence(s) shown of 2 proposed, 6 verified quote(s).
  - "Companies shall modify the monitoring plan in any of the following situations: (a) where a change of company occurs; (e) where any part of the monitoring plan is identified as not being in conformity with the requirements of this Regulation and the company is required to revise it pursuant to Article 13(1)." [1], [2], [3]
  - "Companies shall modify the monitoring plan without undue delay where any of the following situations occurs: (a) a change of company; (e) verifiers have identified any part of the monitoring plan as not being in conformity with the requirements of this Regulation and the company is required by the verifier to revise it in accordance with Article 11(1);" [4], [5], [6]
  - [1] 32015R0757 article 7(2), characters 18738-18816
  - [2] 32015R0757 article 7(2)(a), characters 18817-18854
  - [3] 32015R0757 article 7(2)(e), characters 19327-19518
  - [4] 32023R1805 article 9(2), characters 91160-91268
  - [5] 32023R1805 article 9(2)(a), characters 91269-91293
  - [6] 32023R1805 article 9(2)(e), characters 91803-92023
<!-- translate:end -->

### What translation does not fix

- **The act's vocabulary.** A fluent translation in ordinary English is not the act's English,
  and the extractive answerer needs the act's words (above). This is the largest loss measured.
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
