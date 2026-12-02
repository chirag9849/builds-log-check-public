# Builds log check

A small Claude Code hook that reminds a chat to update your builds log after it has built or changed something.

## What it is for

Some people keep a **builds log**: a folder of notes (any files you like, for example one Markdown file per project) recording what they have built, how it works and its status. It is easy for a Claude Code chat to finish real work and forget to record it there.

This hook closes that gap. It is for Claude Code users who keep such a log and have told Claude, for example in their `CLAUDE.md`, to update it after notable work.

## How it works

It is a **Stop hook**: a command Claude Code runs each time a chat finishes a reply.

1. It reads the chat's own transcript file and counts the project files the chat edited since the builds log was last updated.
2. If that is 2 or more files, it sends the chat back once with a reminder to update the log.
3. The chat decides whether the change was notable. If it was a small tweak, the chat simply ends its turn.

Rules it follows:
- It reminds at most once per batch of edits, and never blocks twice in a row.
- These edits never count as project work: files in your builds log folder; Claude's scratch folders (a `claude…` folder directly inside a `temp` or `tmp` folder); Claude's memory folder (`.claude/projects`); any `docs/` folder; and notes files named README.md, RULES.md, PROGRESS.md, TESTS.md, CLAUDE.md, MEMORY.md or LOG.md. Other temp files and other files under `.claude/` do count; add them with `extra_skip_patterns` if you want them ignored.
- Editing a file inside the builds log folder resets the count. So does a call to the docs tool you name in the settings (see below).
- On any error or missing setting it does nothing and lets the turn end.

It makes no model call and sends nothing over the network.

The reminder the chat receives reads like this (illustrative):

> Builds log check (Asha's rule): this chat changed 2 project files (app.py, utils.py) since her builds log was last updated. If this was a notable build, improvement or install, update the matching file in C:\\Users\\asha\\Builds Log now, as her CLAUDE.md says, and tell her in one line. If it was only a small tweak, a test, or debugging that changed nothing lasting, just end your turn.

## Requirements

- Claude Code.
- Python 3.8 or newer. No other packages.
- Windows, macOS or Linux.

## Install

1. Download `builds_guard.py` and `builds_guard.example.json` and put them in one folder, for example `~/.claude/hooks/`.
2. Copy `builds_guard.example.json` to `builds_guard.local.json` in the same folder and fill it in (see Settings). This file is git-ignored.
3. Add the hook to `~/.claude/settings.json`, using the full path to the script. Use `python3` instead of `python` if that is how Python starts on your computer.

```json
{
  "hooks": {
    "Stop": [
      { "hooks": [ { "type": "command", "command": "python /full/path/to/builds_guard.py" } ] }
    ]
  }
}
```

4. Start a new Claude Code chat. The hook runs at the end of each reply.

If `builds_guard.local.json` is missing, or `builds_log_dir` is blank, the hook stays silent. Check those first if you never see a reminder.

### Try it by hand

You can check it without Claude Code. Make a fake transcript with two edits, then pipe the JSON that Claude Code would send:

```
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Edit","input":{"file_path":"/proj/a.py"}},{"type":"tool_use","name":"Edit","input":{"file_path":"/proj/b.py"}}]}}' > t.jsonl
echo '{"session_id":"test","transcript_path":"t.jsonl"}' | python builds_guard.py
```

It prints `{"decision": "block", "reason": "..."}` with the reminder. Run the second line again and it prints nothing, because it has already reminded about this batch. Delete `builds_guard_state.json` to reset.

## Settings

Read from `builds_guard.local.json` next to the script, or from the file named in the `BUILDS_GUARD_CONFIG` environment variable.

| Key | Meaning |
| --- | --- |
| `builds_log_dir` | Full path of the folder holding your builds log, for example `C:\\Users\\you\\Builds Log` or `/home/you/builds-log`. Required: if blank, the hook does nothing. |
| `owner_name` | Your name, used in the reminder ("<name>'s rule"). |
| `pronoun` | `his`, `her` or `their`, used in the reminder text. |
| `min_files` | Files that must change before a reminder (default 2). |
| `extra_skip_patterns` | List of regular expressions for extra paths that never count as project work. |
| `state_file` | Where reminders are remembered. Blank means `builds_guard_state.json` next to the script, so that folder must be writable. |
| `claude_doc_title` | Optional, advanced. If you also list your builds in a document that Claude edits through a tool, its title. The reminder names it. |
| `claude_doc_id` | Optional, advanced. Text from that document's link. A subagent call whose request mentions it counts as updating the log. |
| `claude_doc_tool_id` | Optional, advanced. Part of the name of the tool that edits that document. Any call to that tool counts as updating the log. |

Leave the three advanced settings blank if your builds log is only a folder of files.

## Limits

- It only sees file edits made through Claude Code's edit tools (Edit, Write, MultiEdit, NotebookEdit). Files changed by shell commands are not counted.
- It reads the last 3 MB of the transcript, so in very long chats the oldest edits are ignored.
- The reminder text assumes you have asked Claude to keep a builds log. The hook does not write the log itself.

## Tests

From the repository folder:

```
python -m unittest discover -s tests
```

## Publishing tool (optional, for maintainers)

`tools/publish_public.py` is the author's helper for publishing a clean public copy of a private repository. You do not need it to use the hook.

It needs `git`, the GitHub CLI `gh`, [gitleaks](https://github.com/gitleaks/gitleaks) (a scanner for leaked keys) and a GitHub `origin` remote. It also reads three private control files that are never published:
- `.publicignore` lists files to leave out of the public copy.
- `.publicreplace` lists text to swap in the public copy only, such as a name.
- `.publiccheck` lists words that block publishing if found.

Dry run: `python tools/publish_public.py` lists what would go public and runs the scans. Without gitleaks installed it always ends with BLOCKED.
Publish: `python tools/publish_public.py --publish` (you type the repo name to confirm).
Its tests: `python -m unittest discover -s tools`. Without gitleaks installed, 2 of them are skipped.
