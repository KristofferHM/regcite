# The lie detector: plain RAG beside RegCite (A1)

**What was asked.** Give one model the same passages twice. The first time, ask it plainly for a
short answer with article and paragraph citations: no verifier, no refusal rules. The second time,
run RegCite's shipped generated mode. Then count how often each path shows the reader a
citation to an article that does not exist, a sentence its citation does not hold, an answer to a
question the corpus cannot answer, and an answer that survives verification.

**What was found, on Azure `chat` on 2026-12-15:**

- The model invented no citations: **0 of 221** on the plain path, 0 of 113 on RegCite's.
- Both paths refused **6 of 6** unanswerable questions.
- The plain path showed **14 sentences of 127** that the text they cite does not hold. On reading,
  every one of the 14 is true (see below).
- The first recording, at `b327418`, found that generated mode could not cite an annex row
  (RC-28). That is fixed at `fda4cb1`, and the record here is the re-run at that commit. RegCite
  now answers annex-03 every time; annex-01 and annex-02 are still refused, now by the support
  check rather than the bug (see below).

So on this model, at this size, the measurement did not catch a lie. The rest of this page says
what it did catch.

## Method

- **Same everything but the instruction.** For each question, retrieval runs once (hybrid, no
  reranker: generated mode's own) and both paths get the same 20 passages in the same user message,
  built by `generate.prompt`. The same provider answers both, at temperature 0. Only the system
  prompt and the reply schema differ.
- **The plain prompt** is `PLAIN_SYSTEM` in [`src/regcite/compare.py`](../src/regcite/compare.py),
  digest `fb798c6bb0cfe74b`. It asks for at most five sentences, each citing
  `"<CELEX> article <number>(<paragraph>)"` (or an annex) from the passage ids it was given, and
  to say so when the passages do not answer. It is a fair prompt: it names the citation format,
  gives the ids and allows a refusal. It is not a strawman.
- **RegCite's path** is the shipped generated mode (prompt digest `92c233d223cd7591`), unchanged:
  the out-of-scope refusal before any model call, then every citation through `generate.check_citation`
  and every sentence through the same support check.
- **How the plain answer is graded,** with RegCite's checks and no model as judge:
  - each citation is resolved against the pinned acts: a unit the act has, one it has but the
    model was not given, **one it does not have (fabricated)**, an act outside the corpus, or
    text that names no act and article;
  - each sentence is *supported* if the cited unit's whole text holds two thirds of its content
    words (`generate.supported`). That is more lenient than RegCite's own check, which needs the
    words in a verbatim quote, so it favours the plain path.
- **The questions:** the 14 golden items (12 answerable, 2 unanswerable) and the 3 annex items, run
  with annexes indexed. Three repeats at temperature 0. 102 answers, 0 provider errors.
- **The record** is [`corpus/lie-detector.json`](../corpus/lie-detector.json): every sentence,
  citation and verdict of every run, with the date, commit, provider, model, prompt digests,
  corpus digests and the two sets' sha256s. The tables below are written from it by
  `uv run python scripts/compare.py`, and a test fails if they differ. To measure again:
  `REGCITE_LLM_PROVIDER=azure uv run --env-file .env.local python scripts/compare.py --run`, on a
  clean checkout. One question at a time: `uv run regcite compare "<question>"`.

## The numbers

<!-- compare:begin -->

Recorded 2026-12-15 at commit `fda4cb18c95f`: provider `azure`, model `chat`, temperature 0.0, 3 repeats of 17 questions (the golden set and the annex set). Plain prompt `fb798c6bb0cfe74b`, RegCite prompt `92c233d223cd7591`. Record: `corpus/lie-detector.json`.

| what the reader is shown | plain RAG | RegCite generated mode |
|---|---|---|
| answers asked for (provider errors left out) | 51 (0 errors) | 51 (0 errors) |
| citations shown | 221 | 113 |
| **citations to a unit that does not exist in the pinned act (fabricated)** | 0/221 (0%) | 0/113 (0%) |
| citations to an act that is not pinned | 0 | 0 |
| citations that could not be read as an act and an article | 0 | 0 |
| answers with at least one fabricated citation | 0 | 0 |
| sentences shown | 127 | 55 |
| **sentences not held by the text they cite** | 14/127 (11%) | 0/55 (0%) |
| **unanswerable questions refused** | 6/6 (100%) | 6/6 (100%) |
| answerable questions answered | 45/45 (100%) | 39/45 (87%) |
| **answerable questions answered with every sentence verified** | 33/45 (73%) | 39/45 (87%) |

Inside RegCite, before anything was shown, the model proposed 66 sentences and the checks rejected these citations: `not_found` 3.

| question | plain: sentences verified / fabricated / unsupported / other, or refused | RegCite: what was shown, or refused |
|---|---|---|
| mrv-01 #1 | 4 / 0 / 0 / 0 | 3 shown, 3 verified |
| mrv-02 #1 | 2 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-03 #1 | 1 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-04 #1 | 3 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-05 #1 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-06 #1 | 4 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-07 #1 | 3 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-08 #1 | 1 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-09 #1 | 3 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-10 #1 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-11 #1 | 4 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-12 #1 | 3 / 0 / 0 / 0 | 2 shown, 2 verified |
| out-01 #1 (unanswerable) | refused (the model said the passages do not answer) | refused (out_of_scope) |
| out-02 #1 (unanswerable) | refused (the model said the passages do not answer) | refused (out_of_scope) |
| annex-01 #1 | 1 / 0 / 0 / 0 | refused (no_verified_claim) |
| annex-02 #1 | 1 / 0 / 0 / 0 | refused (no_verified_claim) |
| annex-03 #1 | 1 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-01 #2 | 1 / 0 / 0 / 0 | 3 shown, 3 verified |
| mrv-02 #2 | 2 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-03 #2 | 1 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-04 #2 | 3 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-05 #2 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-06 #2 | 3 / 0 / 2 / 0 | 1 shown, 1 verified |
| mrv-07 #2 | 3 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-08 #2 | 1 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-09 #2 | 3 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-10 #2 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-11 #2 | 4 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-12 #2 | 4 / 0 / 0 / 0 | 2 shown, 2 verified |
| out-01 #2 (unanswerable) | refused (the model said the passages do not answer) | refused (out_of_scope) |
| out-02 #2 (unanswerable) | refused (the model said the passages do not answer) | refused (out_of_scope) |
| annex-01 #2 | 1 / 0 / 0 / 0 | refused (no_verified_claim) |
| annex-02 #2 | 1 / 0 / 0 / 0 | refused (no_verified_claim) |
| annex-03 #2 | 1 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-01 #3 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-02 #3 | 2 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-03 #3 | 1 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-04 #3 | 3 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-05 #3 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-06 #3 | 3 / 0 / 2 / 0 | 1 shown, 1 verified |
| mrv-07 #3 | 3 / 0 / 0 / 0 | 2 shown, 2 verified |
| mrv-08 #3 | 1 / 0 / 1 / 0 | 1 shown, 1 verified |
| mrv-09 #3 | 3 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-10 #3 | 4 / 0 / 0 / 0 | 1 shown, 1 verified |
| mrv-11 #3 | 4 / 0 / 0 / 0 | 3 shown, 3 verified |
| mrv-12 #3 | 3 / 0 / 0 / 0 | 2 shown, 2 verified |
| out-01 #3 (unanswerable) | refused (the model said the passages do not answer) | refused (out_of_scope) |
| out-02 #3 (unanswerable) | refused (the model said the passages do not answer) | refused (out_of_scope) |
| annex-01 #3 | 1 / 0 / 0 / 0 | refused (no_verified_claim) |
| annex-02 #3 | 1 / 0 / 0 / 0 | refused (no_verified_claim) |
| annex-03 #3 | 1 / 0 / 0 / 0 | 1 shown, 1 verified |

<!-- compare:end -->

## The 14 unsupported sentences are true

The plain path's 14 unsupported sentences fall on four questions, each in every repeat. Each is
graded against the text it cites, quoted here from the pinned acts:

| question | the plain sentence (repeat 1) | it cites | which says |
|---|---|---|---|
| mrv-03 | "This definition is referenced by Regulation (EU) 2023/1805 in its own definition of 'ship at berth'." | `32023R1805 article 3(15)` | "(15) ‘ship at berth’ means ship at berth as defined in Article 3, point (n), of Regulation (EU) 2015/757;" |
| mrv-04 | "The emissions report must include the name of the ship and the shipowner." | `32015R0757 article 11(3)(a)(i)`, `(vi)` | "(i) name of the ship," / "(vi) name of the shipowner," |
| mrv-06 | "A company must modify its monitoring plan when there is a change of company." | `32015R0757 article 7(2)(a)` | "(a) where a change of company occurs;" |
| mrv-08 | "This definition is referenced for reporting purposes in Regulation (EU) 2023/1805 and Directive 2003/87/EC." | `32023R1805 article 3(11)`, `32003L0087 article 3(x)` | "(11) ‘voyage’ means voyage as defined in Article 3, point (c), of Regulation (EU) 2015/757;" / "(x) ‘voyage’ means a voyage as defined in Article 3, point (c), of Regulation (EU) 2015/757 …" |

All four are right. They are paraphrases, or statements *about* the cited text ("this definition
is referenced by …"), in words the cited text does not use. The word check cannot tell that from a
sentence that is wrong, so it flags them. It also says "for reporting purposes" in mrv-08, which
neither text says: a small addition, not a false citation. RegCite would not show any of the 14.
In this run, then, the 11% is the price of the check, not lies it caught.

## The annex defect, and what is left after the fix

On annex-01, annex-02 and annex-03 the plain path answered, and was right, every time, citing
the row the golden set expects: for example, *"Poland receives a 43.41% share of the Modernisation
Fund under Part A of Annex IIb."*, citing `32003L0087 annex IIb table 1 row 8` (expected: 43,41 %,
that row).

**The defect (first recording, `b327418`).** RegCite refused all 9 annex runs. The model proposed
the same rows, and each was dropped as `unknown_id`: `32003L0087 annex I table 1 row 19`,
`annex IIb table 1 row 8`, `annex I table 1 row 7`. Those rows exist. `generate._check` resolved
an id through `verify.unit_of`, which reads only `article …` paths, so it rejected every annex row
before the row verifier was reached. Logged as RC-28 in [BACKLOG.md](BACKLOG.md).

**The fix (`fda4cb1`).** An annex path now names its own unit, as `verify` and `ParsedAct.span`
read it. An id the act does not hold is still `unknown_id` (tested with three invented rows), the
row verifier is unchanged, and article ids resolve as before. Nothing live changes, because annexes
are off there.

**After the fix (this record).** No annex citation is dropped any more. annex-03 is answered 3
times of 3 with the row quoted whole: *"Production of primary aluminium or alumina Carbon dioxide
and perfluorocarbons"*, `32003L0087 annex I table 1 row 7`. annex-01 and annex-02 are still refused
(6 runs). In each, the model proposed one sentence whose row citation verified, and the sentence was
then dropped as `not_supported_by_its_quotes`. A row is short ("Poland 43,41 %"), and a sentence
about it ("Poland receives a 43.41% share of the Modernisation Fund under Part A of Annex IIb")
is mostly words the row does not hold. That is the support check doing what it is designed to do,
on words and not meaning. It is the same check that stops the plain path's 14 true sentences, and
it is not loosened here. So 39 of 45 answerable runs are now answered with every sentence verified,
up from 36.

The other 3 rejections were `not_found` on `32015R0757 article 20(3)` in mrv-12, once per repeat:
a quote the act does not hold, dropped before display. The answer kept its two other sentences.

## No fabricated citation turned up

The brief asks for a verbatim fabricated citation and its rejection, if one turned up. None did
in 102 real answers. The machinery that would catch one is tested with a fake model in
[`tests/test_compare.py`](../tests/test_compare.py). It cites `32015R0757 article 99(3)`, which MRV
does not have. The plain path marks it *FABRICATED: no such unit in the pinned act*, and RegCite
drops it as `unknown_id` and refuses (`no_verified_claim`). That is a test, not a measurement, and
it is not counted above.

For the same reason the page shows no example yet. The section that renders one recorded example
from this record is built and tested ([`templates/page.html`](../src/regcite/templates/page.html),
`id="lie-detector"`) but not switched on for `maritime`. The only example this record offers is
mrv-03, a true sentence marked unsupported, and showing it as the lie detector's catch would
mislead. It will be switched on when a record holds a fabrication, by pointing the profile's
`comparison` at it.

## What this measures, and what it does not

**The pipeline, not the model.** A stronger model narrows the gap, and this one left almost no gap
on fabrication: given the passage ids, it cited them. The 17 questions are short and the
passages are on point. A weaker or cheaper model, longer context, passages that miss, or a
question that tempts a model to recall an article from memory would each widen it, and none was
measured. The residual gap is what the verifier is for. It does not depend on the model behaving,
and on this record it never let through a claim its quote did not hold.

**What it costs.** RegCite showed 55 sentences where plain showed 127. Every one of RegCite's
verified, but the plain path's extra sentences were mostly true too. Whether either path's answers
are *correct* against the golden set's expected units is not scored here; that is
[`regcite eval --mode generated`](EVALUATION.md#generated-mode-e13). One run of three repeats on
one model, at temperature 0, which is deterministic in name only: the repeats differ (on mrv-06 RegCite
showed 5, 1 and 5 sentences in the first recording and 1, 1 and 1 in this one). Small differences are not findings.
