# Changelog

## v0.1.2 - 2026-12-02
- New: `python builds_guard.py --demo` shows the reminder for a made-up chat, on any system, and checks your settings file. `--help` and `--version` work too, and a run by hand in a terminal no longer waits silently for input.
- Fixed: a new batch of edits after a builds log update was never reminded about when it had the same number of files and the same last file as the batch before. In long chats, an old edit leaving the 3 MB window no longer causes an extra reminder.
- Fixed: a damaged or half-written state file turned the hook off for good, and two chats ending at once could damage it. The file is now written safely, and a damaged one counts as empty.
- Fixed: a settings file saved with a byte order mark or as UTF-16 (as Windows PowerShell 5.1 can do) was ignored.
- Fixed: `~` and environment variables now work in `builds_log_dir` and `state_file`. Before, `~/builds-log` never matched, so the log update itself counted as project work.
- Fixed: one `extra_skip_patterns` entry with its own flags, such as `(?i)`, or one that is not a regular expression, such as `*.tmp`, turned the hook off. The setting given as one string skipped almost every file.
- Fixed: one file written with two kinds of slash, such as `C:\proj\app.py` and `c:/proj/app.py`, counted as two files.
- Fixed: a Windows path written with single backslashes that still parses as JSON, such as `C:\builds` (`\b` is an escape), was used as a wrong folder, so log updates counted as project work. The hook now explains it on stderr and stays silent. A blank or non-number `min_files` falls back to 2, and a null `extra_skip_patterns` counts as empty.
- Updating keeps an existing install as it was: the settings file, the hook command and the state file of 0.1.0 and 0.1.1 work unchanged. A chat the old version already reminded is not reminded again about the same edits, and extra words after the script in the hook command are noted on stderr and ignored, as before.
- Fixed: file names in the reminder are split at either kind of slash, so a Windows transcript read on macOS or Linux names `a.py`, not the whole path.
- Fixed: an edit whose text held a Unicode line or paragraph separator (U+2028, U+2029, U+0085) was lost, because the transcript line was split there. A tool call whose input is not an object no longer turns the check off for that chat.
- Fixed: several chats ending at the same moment could drop each other's record in the state file, so a chat was reminded again. The hook now reads the file back and merges its entry.
- File names in the reminder are shown with control and line-break characters as `?` and cut at 100 characters, so a file name cannot add text of its own to the reminder.
- A settings value of the wrong type is read as text when it is a number (a doc id) and explained on stderr otherwise, instead of turning the hook off without a clear reason.
- When the hook stays silent because of an error or missing settings, it now writes one line starting with `builds_guard:` to stderr that says why.
- The example settings leave `builds_log_dir` and `owner_name` blank, so a copied but unfilled settings file sends no reminder about a folder that does not exist.
- README: a Windows example of the hook command, a way to test the exact command before a chat, a quick start, a sample `CLAUDE.md` line, a hook command that cannot trap a chat when the path is wrong, a section for when no reminder ever comes, and the exact reminder text.
- Tests run on GitHub Actions on Windows, macOS and Linux.
- Publishing tool (maintainers only, not part of the hook): replaced by the shared v2 tool. It scans the public history, tags and releases too, catches personal folder paths and split or encoded words, fails on a stand-in rule that matches nothing, and uploads release files from the cleaned copy with notes from this file.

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
