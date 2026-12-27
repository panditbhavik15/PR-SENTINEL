## Summary
<!-- What changed and why? Link related issue / TASK_BOARD ID (e.g. PR-008). -->

## Checklist
- [ ] Scope is focused (no unrelated refactors).
- [ ] Provider-agnostic `core/` boundary preserved (no Git/LLM SDK imports in `core/`).
- [ ] File-Status Ledger invariant preserved (no silent file skips).
- [ ] Untrusted repo content handled safely (no `shell=True`, no code execution, secrets redacted).
- [ ] No real secrets, tokens, or unverified benchmark numbers added.
- [ ] Documentation / `TASK_BOARD.md` / `DECISIONS.md` updated if architecture or contracts changed.

## Evidence (Required)
<!-- Paste exact commands run and actual output summary. Mark unrun checks as NOT RUN. -->
- Tests / checks run:
- Results:
- Known limitations:
