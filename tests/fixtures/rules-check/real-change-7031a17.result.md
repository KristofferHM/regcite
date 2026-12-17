## rules-check: real-change-7031a17.diff

| rule | rests on | verdict | evidence in the change |
|---|---|---|---|
| Tests: never weakened, no new skip/xfail | .claude/rules/tests.md:5 | PASS | `tests/test_translate.py` is a new file. It has no skip, no xfail and no loosened assertion. The two record tests have no record to read yet, so they fail until the next commit. That is deferred, not weakened. |
| Tests: no network, scripted model, pinned model cache | .claude/rules/tests.md:8 | PASS | Every model is `ScriptedProvider` (`scripted()`, `by_the_set`). `cli.llm_provider` is monkeypatched. |
| Tests: no secrets in fixtures | .claude/rules/tests.md:10 | PASS | None in the diff. |
| Tests: new behaviour gets a failing case first | .claude/rules/tests.md:11 | FAIL | The new behaviour (`--translate-question` on ask, eval and serve) has about 400 lines of tests. Neither the commit message nor the diff shows any of them failing without the change. Doubt: the tests may have been run red first, but nothing in the change says so. |
| Tests: name the claim; record assertions hold only what must stay true | .claude/rules/tests.md:13 | PASS | Test names state their claims. `test_the_record_holds_what_translation_cannot_change` asserts invariants, not the whole file. |
| Docs: every number links to its run, date and commit | .claude/rules/docs.md:7 | FAIL | `docs/SWEDISH.md` `+` lines: "reproduces the English results exactly, 16/17 with the same item failing" and "At best the Swedish questions do as well as the English ones: 16/17, not 17/17". Neither links to a committed run, date or commit. The only support is a test, and the commit message says the record comes later. The sentence "the table says where it is" points at an empty `<!-- translate:begin -->` / `<!-- translate:end -->` block. |
| Docs: rewrite, never leave a contradiction | .claude/rules/docs.md:12 | FAIL | `README.md` keeps "No flag ships. Quotes are never translated." as context, directly above the added paragraph that describes the shipped `--translate-question`. `docs/EVALUATION.md` "Swedish questions (A2)" still says "Nothing ships" and was not touched. `docs/SWEDISH.md` and the ADR 0003 addendum were handled correctly. |
| Docs: findings, not adjectives | .claude/rules/docs.md:5 | PASS | The new prose states findings and limits plainly. |
| Docs: say what was not measured | .claude/rules/docs.md:6, 7 | PASS | `docs/SWEDISH.md` gains a "What translation does not fix" section. |
| Docs: generated tables written by script, never by hand | .claude/rules/docs.md:9 | PASS | The marker block is empty. `scripts/translate_sv.py` writes it, and `test_the_doc_is_the_translated_record` holds it equal. |
| Docs: claims about code checked against the code | .claude/rules/docs.md:14 | PASS | The system prompt in `docs/SWEDISH.md` matches `translate.SYSTEM`. The 502, the error when no model is configured, and the eval behaviour all match the code. |
| Docs: relative links, no secrets or hosts | .claude/rules/docs.md:15, 17 | PASS | The links are relative. No host or secret appears. |
| Evidence rules (verifier, generate, answer, entailment, compare) | .claude/rules/evidence.md | NOT APPLICABLE | No file in the rule's paths is touched. The change translates only the question, which the rule allows. |
| Corpus rules | .claude/rules/corpus.md | NOT APPLICABLE | Nothing under `corpus/`, `data/` or `scripts/fetch_*.py` changes. `scripts/translate_sv.py` is not a fetch script. |
| ADR 0001 (scope), 0003 (embeddings), 0006, 0007, 0010 | docs/adr/ | NOT APPLICABLE | The English corpus, the model pins and the refusal logic are unchanged. The provider is selected by configuration, and the flag is an error when none is configured, so there is no silent failover. |
| ADR 0005 / EVALUATION: "Unverified displayed quotes always fail" | docs/adr/0005-evaluation-gate.md:9, docs/EVALUATION.md:62 | FAIL | `cli.py` `@@ -265` `+`: `if translate is not None: print("Gate: not run ..."); return 0`. This returns before `gate(run, baseline)`. Doubt: I did not see where the "one unverified quote fails the run" invariant is enforced. If it lives in `gate()` or after this point, a translated eval can exit 0 with an unverified quote. |
| EVALUATION: the owner writes the oracle | docs/EVALUATION.md:5 | PASS | `golden-sv.yaml` and the golden sets are unchanged. The scripted translator only looks up existing items. |
| EVALUATION: baseline first, changing a baseline is its own PR | docs/EVALUATION.md:64-70 | PASS | No baseline is written. `eval --translate-question --write-baseline` is refused with exit 2. |

VERDICT: FAIL (4 rules)
- Tests, failing case first: show in the commit message or diff that the new tests fail without the change.
- Docs, numbers need a source: remove "16/17" from `docs/SWEDISH.md` until the record exists, or link it to the committed record with date and commit.
- Docs, contradiction: delete or mark as superseded "No flag ships." in `README.md`. Update the "Swedish questions (A2)" section in `docs/EVALUATION.md` to mention A2b.
- ADR 0005 invariant: make a translated eval still fail on any displayed quote that does not verify before it returns 0. Alternatively, point to where the invariant is enforced and show it is not skipped.
