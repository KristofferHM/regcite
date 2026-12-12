# The stranger test, re-run on 12 Dec 2026

Sprint 0's gate was that someone with only the README could run RegCite. This is that test again, a week and a
half of features later: `main` at `4779140` cloned from GitHub into an empty folder outside the working copy, and
`README.md` followed top to bottom, literally. Where the README was wrong or silent, the README was fixed (in the same
commit as this file), not the technique.

**Verdict: a stranger could run the app, the evaluation and the page from the README as it was; they could not run
the tests, and one command in it pointed at a file that does not exist.** With the corrections below, every command
in the README ran first time in the fresh clone.

## The machine

- Windows 10, git-bash, `uv 0.11.19`. The host Python is 3.10; `uv sync` downloaded CPython 3.12.12 itself (the
  project pins `>=3.12,<3.13`). The README said "Needs Python"; it needs only uv.
- "Already set up but with no memory of the project": uv's package cache was warm, so `uv sync` resolved from it.
  The project's own model cache was not: every command ran with `REGCITE_CACHE` pointing at a new, empty folder, so
  the embedding model, the reranker and every vector were fetched or built from nothing, as on a stranger's laptop.
  (Steps 05 and 06 were first run against the existing cache by mistake; their times are kept for comparison.)
- Network on. The corpus texts are **not** in the repository (only their SHA-256 digests in `corpus/manifest.yaml`),
  so the fetch is required; it worked against EUR-Lex Cellar on the first attempt.

## The steps

Times are wall clock for the whole command, including `uv run` start-up.

| # | Command (README order) | First time? | Wall time | Note |
|---|---|---|---|---|
| 01 | `git clone https://github.com/KristofferHM/regcite.git` | yes | 3.1 s | `4779140` |
| 02 | `uv sync` | yes | 22.1 s | downloaded CPython 3.12.12, built the project |
| 03 | `uv run python scripts/fetch_corpus.py` | yes | 5.3 s | three acts, digests `OK` |
| 04 | `uv run python scripts/fetch_corpus.py --check` | yes | 0.9 s | no network |
| 05 | `uv run python scripts/fetch_model.py` | yes | 42.1 s | 65 MB into the empty cache (4.5 s when already cached) |
| 06 | `uv run regcite eval` | yes | **159.2 s** | first run embeds all 1,132 passages; 47.9 s with vectors cached. Gate passed, 13/14, 90/90 verified. Its reranking comparison was skipped: see finding 3 |
| 07 | `uv run regcite search "fine for a vessel that missed its target"` | yes | 5.8 s | hybrid, both ranks shown |
| 08 | `uv run regcite ask "What must the monitoring plan contain?"` | yes | 2.8 s | 35 quotes |
| 09 | `uv run regcite agent "..." --provider scripted --script replies.json` | **no** | 24.1 s | `replies.json` does not exist: finding 1 |
| 10 | `uv run regcite agent-eval` | yes | 14.7 s | gate passed |
| 11 | `uv run regcite serve` | yes | 9.4 s to `/healthz` | vectors cached by step 06 |
| 12 | `curl -s http://127.0.0.1:8501/ask ...` (README's three curls) | yes | 0.5 s each | 35 verified quotes; `/trace/<id>` served it back; `/healthz` 1,132 passages |
| 13 | `uv run python scripts/check_leaks.py` | yes | 9.4 s | `leak check: clean` |
| 14 | `uv run pytest` | **no** | 67.9 s to the first error (`-x`); 359.8 s without | 749 passed, 5 errors, after one more fetch; see finding 2 |
| 15 | `uv run python scripts/fetch_corpus.py --xhtml` | yes | 3.2 s | not in the README |
| 16 | `uv run python scripts/fetch_corpus.py --corpus reach` | yes | 23.7 s | in the README's REACH section, not before the tests |
| 17 | `uv run python scripts/fetch_model.py --reranker` | yes | 47.5 s | 88 MB; not in the README |
| 18 | `uv run pytest` | yes | 202.6 s | **754 passed** |
| 19 | `uv run regcite ask "What must be monitored and reported for a ro-ro cargo?"` | yes | 4.0 s | the "no cloud account" section |
| 20 | `uv run regcite ask --corpus reach "Who must register a substance under REACH?"` | yes | 4.2 s | |
| 21 | `uv run regcite eval --corpus reach` | refuses, as documented | 2.0 s | "the reach profile has no golden set and no baseline" |
| 22 | `uv run regcite ask "..." --mode generated` with no key | refuses, as it should | 1.0 s | not run with a key: no secrets in this test |

Not run: generated mode with a key (needs a secret), `uv sync --no-dev --extra serve` (it would strip the test tools
from the same environment). One harness artefact, not a README fault: a `curl -o /dev/null` inside `bash -c` on
Windows exited 23 after printing `HTTP 200`.

**Total for a stranger following the corrected README**, from clone to green tests: about 10 minutes of machine time
(clone 3 s, sync 22 s, three corpus fetches 32 s, two model fetches 90 s, a cold `eval` 159 s, the tests 203 s), most
of it embedding and the tests.

## What failed, exactly

**Step 09.** The README's agent example named a file that is not in the repository:

```
ERROR provider unusable: the script replies.json cannot be read: [Errno 2] No such file or directory: 'replies.json'
```

**Step 14.** `uv run pytest` straight after the README's setup:

```
E           Failed: C:\...\regcite-fresh\data\xhtml missing: run 'uv run python scripts/fetch_corpus.py --xhtml'
tests\test_annex.py:48: Failed
ERROR tests/test_annex.py::test_a_row_states_its_annex_table_columns_unit_and_row
```

and, after `--xhtml` and the REACH fetch:

```
E           Failed: ['missing C:\...\regcite-fresh-cache\models\Xenova--ms-marco-MiniLM-L-6-v2\a09144355adeed5f58c8ed011d209bf8ee5a1fec\config.json', ...]: run 'uv run python scripts/fetch_model.py --reranker'
ERROR tests/test_rerank.py::test_the_reranker_is_deterministic
ERROR tests/test_rerank.py::test_off_restores_todays_order_and_on_changes_it
ERROR tests/test_rerank.py::test_a_lookup_is_not_reranked
ERROR tests/test_rerank.py::test_no_network_with_the_reranker_on
ERROR tests/test_rerank.py::test_eval_report_holds_both_variants_after_a_run
749 passed, 5 errors in 346.29s (0:05:46)
```

Each error names the command that fixes it, so a patient stranger gets there; CI does these fetches
(`.github/workflows/ci.yml`) and the README did not.

## README corrections

1. **The agent example** now names a committed script and a real question:
   `uv run regcite agent "Who issues the MRV document of compliance?" --provider scripted --script examples/agent-replies.json`
   (the replies of the `who-issues-the-document` scenario; it verifies MRV Article 17(1)).
2. **The tests' fetches** are listed before `uv run pytest`: `fetch_corpus.py --xhtml`, `fetch_corpus.py --corpus reach`,
   `fetch_model.py --reranker`, with the suite's time.
3. **"Evaluate it in one command"** now says the setup needs the network, that the first run embeds every passage
   (about 2.5 minutes here, under a minute after), and that the reranking comparison in the report is skipped until
   the reranker is fetched. The report does say so (`Not compared: the on variant could not run`), but only at the
   bottom of a long table.
4. **"Needs Python"** became "needs uv": `uv sync` fetches Python 3.12 when the host has another.
5. **Generated mode** names the Azure provider and its four `REGCITE_AZURE_*` variables beside NVIDIA's; the README
   said only NVIDIA, while the newest committed record is Azure's.
6. **The cold start** of the live app is about 30 s (30.7 s measured today), not 25.
7. **The demo link** pointed at `docs/DEMO.md`, an earlier plan with blanks; it now points at the rehearsed
   [`DEMO.md`](../DEMO.md), and `docs/DEMO.md` says which is which.

`tests/test_readme.py` now fails if a `scripts/` or `examples/` path in the README is not in the checkout, so the
first finding cannot come back silently.
