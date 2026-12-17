# Attribution

Two Claude Code agents in this repository, and two conventions in one of its rules, are adapted
from **claude-code-best-practice** by Shayan Rais,
<https://github.com/shanraisshan/claude-code-best-practice>, under the MIT licence (notice below).
The ideas are that work's; the rewriting for this repository is ours. Nothing was copied verbatim.

| here | adapted from | what was kept | what was changed |
|---|---|---|---|
| [`.claude/agents/rules-check.md`](../.claude/agents/rules-check.md) | `rpi/constitutional-validator.md` | Checking a proposed change against a written constitution before it is accepted, with a verdict and the evidence for it. | The constitution is this repository's own: `CLAUDE.md` if present, `.claude/rules/`, the ADRs in `docs/adr/`, the gates in `docs/EVALUATION.md`. The source's generic principles (API-first, cloud-native, multi-tenant, platform against product) and its 0-10 scores are dropped. One verdict per rule (PASS, FAIL, NOT APPLICABLE) with the file and line it rests on, doubt resolved to FAIL, and read-only tools. |
| [`.claude/agents/brief-check.md`](../.claude/agents/brief-check.md) | `rpi/requirement-parser.md` | Turning a request into structure, and flagging what is missing or ambiguous. | It checks a written brief instead of parsing a request: five checks (exact files, exit criteria, a falsifier fixed in advance, what not to touch, a stop-and-report) and ACCEPT or REJECT. The source's clarifying questions to the user, and "better to pause than proceed", are replaced by the default an unattended session would take, since sessions here cannot ask. |
| two bullets in [`.claude/rules/docs.md`](../.claude/rules/docs.md) | `rpi/documentation-analyst-writer.md`, `rules/markdown-docs.md` | "Validate against source code"; "use relative links between docs". | Each rewritten as one line for this repository. The source rule's folder layout, badges and back-navigation links describe its own repository and were not taken; no documentation agent was added. |

Not taken: the research, plan and implement commands (this repository already has a brief and a
gate, and a second pipeline would compete with it); the product-manager, senior-engineer,
code-reviewer and CTO-advisor agents; the presentation, weather, time and sound material.

The agents are shown to work on this repository in `tests/fixtures/rules-check/` and
`tests/fixtures/brief-check/` ([WORKING-WITH-CLAUDE.md](WORKING-WITH-CLAUDE.md)).

## Licence of the adapted work

```
MIT License

Copyright (c) 2025-2026 Shayan Rais

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
