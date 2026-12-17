## rules-check: real-change-da9a323.diff

| rule | rests on | verdict | evidence in the change |
|---|---|---|---|
| CLAUDE.md (root) | n/a | NOT APPLICABLE | The repository has no root `CLAUDE.md`, so there is nothing to check. |
| Tests: never weakened to go green | .claude/rules/tests.md:3 | PASS | `tests/test_translate.py` only adds a test. No assertion is loosened, and there is no new `skip` or `xfail`. The expected string `GATE FAILED mrv-06: 1 displayed quote(s) do not verify` is derived from the tampered `verified=first.displayed - 1`. It is not copied from output. |
| Tests: no network, no secrets | .claude/rules/tests.md:6 | PASS | The new test uses the `ScriptedProvider` fixture `model`. `evaluate` is monkeypatched, and the golden file is written to `tmp_path`. No key or fetch is added. |
| Tests: failing case first | .claude/rules/tests.md:10 | PASS | The commit message says "The test was written first and failed (exit 0) before the change." That is the recorded result, but the diff cannot prove it. |
| Tests: test names its claim | .claude/rules/tests.md:11 | PASS | The function name is `test_a_translated_evaluation_still_fails_on_an_unverified_quote`. The docstring cites ADR 0005. The assertions check exit code 3 and the one failing item, not a whole file. |
| Evidence: quote verification, no translated evidence, refusals, measured change | .claude/rules/evidence.md:10-22 | NOT APPLICABLE | The change touches none of `verify.py`, `generate.py`, `answer.py`, `entailment.py` or `compare.py`. It edits `cli.py`, `evaluate.py`, docs and a test. |
| Corpus: digests, CELEX, golden sets, baselines, records | .claude/rules/corpus.md:8-23 | NOT APPLICABLE | No file under `corpus/`, `data/` or `scripts/fetch_*.py` is changed. Links to `corpus/swedish-translated.json` are read-only. No baseline is written. |
| Docs: every number has a source, date and commit | .claude/rules/docs.md:9 | PASS | `docs/EVALUATION.md` hunk, lines +44 to +49: "2/17 to 7/17 … 16/17 … (2026-12-16, commit 7031a17, `azure:chat`)" with a link to `corpus/swedish-translated.json`. The record names commit `7031a17f2258`. `SWEDISH.md` lines 232, 239 and 240 show the same date, 2/17, 7/17 and 57/57 verified quotes. The `README.md` hunk adds no new number. |
| Docs: findings, not adjectives; negative results plain | .claude/rules/docs.md:11-14 | PASS | The text gives counts and keeps the negative result in view ("against 16/17 for English"). It adds no adjectives. |
| Docs: rewrite, don't append; no contradiction left | .claude/rules/docs.md:17 | PASS | "No flag ships" and "Nothing ships" are replaced in place by "No multilingual model ships; translating the question does". |
| Docs: statements about code checked against code | .claude/rules/docs.md:19 | PASS | "a translated `eval` is not compared with the baseline, but an unverified quote still fails it" matches the new branch in `cli.py` (`return 3` on `unverified_quotes`). |
| Docs: relative links, no secrets, generated tables | .claude/rules/docs.md:15-23 | PASS | The links `SWEDISH.md` and `../corpus/swedish-translated.json` are relative. No marker-delimited table is edited. No secret or endpoint host is added. |
| ADR 0005: unverified displayed quotes always fail | docs/adr/0005-evaluation-gate.md:9 | PASS | `evaluate.py` extracts `unverified_quotes()`, and `gate()` still calls it. The translated branch in `cli.py` now prints `GATE FAILED …` and returns 3. It sits before the `--no-gate` branch, so `--no-gate` cannot skip it. |
| ADR 0005: other clauses (two gates, no invented thresholds, owner writes oracle) | docs/adr/0005-evaluation-gate.md:9 | NOT APPLICABLE | No threshold, baseline or golden item is changed. |
| ADRs 0001-0004, 0006-0011 (scope, index, embeddings, chunking, refusal, providers, agent, image, supervisor) | docs/adr/ | NOT APPLICABLE | The change adds no act, index, embedding model, chunking rule, refusal rule, provider, agent or supervisor, and nothing about the image. |
| EVALUATION: the owner writes the oracle | docs/EVALUATION.md:3-7 | NOT APPLICABLE | No golden item, expected citation or label is supplied or changed. |
| EVALUATION: baseline first | docs/EVALUATION.md:64-70 | PASS | No baseline is touched. Invariants still fail without a baseline, as line 66 requires, and the translated path now enforces that. |

VERDICT: PASS
