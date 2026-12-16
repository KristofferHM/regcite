---
name: unattended
description: Run this session without stopping to ask. Use when the owner is away, when a brief says to run unattended, or when told "use the unattended skill".
disallowed-tools: AskUserQuestion
---

# Unattended: never park on a question

Nobody is watching this session. A question left waiting stops the work for hours with the tree
uncommitted, which is worse than any reasonable default. So:

1. **A decision is needed: apply the pre-registered rule.** Look in this order: the brief in
   `docs/briefs/`, the rules in `.claude/rules/`, the ADRs in `docs/adr/`, the gates in
   `docs/EVALUATION.md`. If one decides it, follow it and name it in the commit message.
2. **No rule decides it: take the safe default and write it down.** Append to
   `DECISIONS-PENDING.md` at the repository root, then continue:

   ```
   ## <date> <brief or task>
   - Question: <what you would have asked, in one sentence>
   - Default taken: <what you did, and why it is the safe one>
   - To undo: <the file, commit or flag that reverses it>
   ```

   The safe default is the one that is easiest to undo and claims the least: measure rather than
   ship, keep a flag off, leave a golden set or baseline unchanged, do not deploy.
3. **Commit at every green boundary** (tests and ruff pass) so that a limit or a crash lands on a
   committed tree. `DECISIONS-PENDING.md` is committed with the work it concerns.
4. **Never do unattended** what cannot be undone or reaches outside the repository beyond what the
   brief names: no force push, no deploy the brief did not ask for, no setting changed on a live
   service, no secret read. Write those down as pending and stop that branch of the work.
5. **End with the brief's stop-and-report**, listing every entry added to `DECISIONS-PENDING.md`.
