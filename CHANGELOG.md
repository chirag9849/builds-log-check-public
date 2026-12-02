# Changelog

## v0.1.1 - 2026-12-02
- Fixed: edits to notes files (README.md, CLAUDE.md and others), `docs/`, temp folders and Claude's memory now really are ignored. A broken path pattern meant they were counted before.
- Fixed: only files inside the builds log folder reset the count. Before, any path containing the folder's name did.
- Publishing tool: clear message when gitleaks is missing; its tests run without gitleaks (2 skipped).
- README rewritten for new users: what a builds log is, requirements, install steps, limits.

## v0.1.0 - 2026-12-02
- Stop hook that reminds a Claude Code chat, once per batch of edits, to update your builds log.
- Settings read from a git-ignored `builds_guard.local.json` (example file included).
- Fails open: any error or missing setting lets the turn end.
- Unit tests in `tests/`.
