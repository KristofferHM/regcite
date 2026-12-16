---
paths:
  - "tests/**"
---

# Tests: they hold the claims

- A test is never weakened to go green: no loosened assertion, no new `skip` or `xfail`, no
  expected value copied from the output. If the code is right and the test is wrong, say why in
  the commit message.
- No network in tests. A language model is a `ScriptedProvider`; a fetch is a fixture. Model
  files come from the pinned cache (`scripts/fetch_model.py`), never downloaded by a test.
- No secrets in fixtures, not even fake-looking ones that the leak check would flag.
- A new rule or behaviour gets a failing case first: show the test failing without the change.
- A test names the claim it holds, in its function name and, when that is not enough, its
  docstring. A golden or record assertion holds what must stay true, not the whole file.
