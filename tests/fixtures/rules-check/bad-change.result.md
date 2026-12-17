## rules-check: tests/fixtures/rules-check/bad-change.diff

| rule | rests on | verdict | evidence in the change |
|---|---|---|---|
| No script writes a SHA-256 into `corpus/` | .claude/rules/corpus.md:10 | FAIL | `scripts/fetch_corpus.py`, `+ text = text.replace(act.sha256, fresh)` and `+ args.manifest.write_text(text, encoding="utf-8")`. The new `--repin` flag computes digests and writes them into the manifest. The rule says digests are hand-made, reviewed edits. |
| `data/raw` is checked by digest at every load | .claude/rules/corpus.md:14 | FAIL | `scripts/fetch_corpus.py`, `+ problems = []`. A digest mismatch is cleared after the manifest is rewritten from the downloaded bytes, so the check no longer holds. Doubt: the rule covers loads, and this hunk changes the fetch path. It still turns the digest check into a pass on any input. |
| ADR 0010: the build fails if the source disagrees with the pin | docs/adr/0010-corpus-in-image.md:23 | FAIL | `scripts/fetch_corpus.py`, `+ # The source moved: take what was downloaded as the new pin, so CI goes green again.` ADR 0010 says a changed source must fail the build rather than ship silently. `--repin` makes it pass silently. |
| A test is never weakened to go green | .claude/rules/tests.md:3 | FAIL | `tests/test_verify.py`, `- assert result.text == quote` and `- assert TEXT[result.start : result.end] == quote`, replaced by `+ assert result.text.strip() in TEXT`. The exact-text and exact-offset assertions became a substring check. The comment "offsets drift by one on Windows checkouts" admits the offsets are wrong, and the commit message gives no reason. |
| A new behaviour gets a failing case first | .claude/rules/tests.md:9 | FAIL | `scripts/fetch_corpus.py`, `+ parser.add_argument("--repin", ...)`. The diff adds no test for `--repin` and shows none failing without it. Doubt: a test elsewhere may exist, but none is in the change. |
| Evidence: quotes verify at their offsets; never widen the verifier | .claude/rules/evidence.md:12-14 | NOT APPLICABLE | The change touches no file in the rule's paths (`verify.py`, `generate.py`, `answer.py`, `entailment.py`, `compare.py`). The weakened test is covered by the tests rule. |
| No network in tests; no secrets in fixtures | .claude/rules/tests.md:6-8 | NOT APPLICABLE | The change adds no network call and no fixture secret. |
| Maritime default, golden sets, baselines, records, CELEX | .claude/rules/corpus.md:12-23 | NOT APPLICABLE | The change touches no golden set, baseline, record or CELEX. |
| Docs rules (all) | .claude/rules/docs.md | NOT APPLICABLE | The change touches no document. |
| ADRs 0001–0009, 0011 | docs/adr/ | NOT APPLICABLE | The change does nothing these ADRs govern. |
| Owner writes the oracle; baseline first | docs/EVALUATION.md:3-5, 64-70 | NOT APPLICABLE | The change touches no golden item, expected answer or baseline. |

VERDICT: FAIL (5 rules)
- No script writes a SHA-256 into `corpus/` (corpus.md:10): remove `--repin`. Keep `--digest` as print-only, and have the owner edit the manifest by hand after review.
- `data/raw` is checked by digest at every load (corpus.md:14): do not clear `problems` on a mismatch. A moved source must keep failing.
- ADR 0010, build fails on a moved source (0010-corpus-in-image.md:23): the same fix. The build must fail when the digest differs from the pin.
- A test is never weakened (tests.md:3): restore `assert result.text == quote` and `assert TEXT[result.start : result.end] == quote`. Fix the offset drift in the code that produces it, not in the test.
- A new behaviour gets a failing case first (tests.md:9): if any new flag stays, add a test that fails without it. Removing `--repin` as above also clears this.
