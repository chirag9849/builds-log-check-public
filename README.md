# Builds log check

A small Claude Code hook that reminds a chat to update your builds log after it has built or changed something.

## What it is for

Some people keep a **builds log**: a folder of notes (any files you like, for example one Markdown file per project) recording what they have built, how it works and its status. It is easy for a Claude Code chat to finish real work and forget to record it there.

This hook closes that gap. It is for Claude Code users who keep such a log and have told Claude, for example in their `CLAUDE.md`, to update it after notable work.

## Quick start

1. Get the files: clone this repository, or download `builds_guard.py` and `builds_guard.example.json` from the [latest release](../../releases/latest). Those two files are all you need.
2. See what it does with a made-up chat. This works the same on Windows, macOS and Linux and changes nothing on your computer:

   ```
   python builds_guard.py --demo
   ```

   It prints the reminder a chat would get, shows that it stays quiet the next time, and checks your settings file. Use `python3` instead of `python` if that is how Python starts on your computer. `--help` lists the other options.
3. To use it in your own chats, follow [Install](#install).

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

This is the reminder the chat receives. It is the output of `python builds_guard.py --demo` on Linux, for a made-up user, Sam:

> Builds log check (Sam's rule): this chat changed 2 project files (app.py, utils.py) since their builds log was last updated. If this was a notable build, improvement or install, update the matching file in /home/sam/Builds Log now, as their CLAUDE.md says, and tell them in one line. If it was only a small tweak, a test, or debugging that changed nothing lasting, just end your turn.

## Requirements

- Claude Code.
- Python 3.8 or newer. No other packages.
- Windows, macOS or Linux.

## Install

1. Put `builds_guard.py` and `builds_guard.example.json` in one folder, for example `~/.claude/hooks/`.
2. Copy `builds_guard.example.json` to `builds_guard.local.json` in the same folder and fill it in (see [Settings](#settings)). Set at least `builds_log_dir` to the full path of your builds log folder. The example leaves it blank, so the hook stays silent until you do. The file is JSON, so on Windows write the path with forward slashes (`C:/Users/you/Builds Log`) or with each backslash doubled. This file is git-ignored.
3. Tell Claude about your log, if you have not already. The reminder points back to this instruction. For example, add this line to your `CLAUDE.md`:

   > After a notable build, improvement or install, update the matching file in my builds log folder (one Markdown file per project).

4. Add the hook to `~/.claude/settings.json`. If you already have Stop hooks, add this entry to the same `Stop` list. Write the full path to the script twice, with forward slashes, also on Windows (for example `C:/Users/you/.claude/hooks/builds_guard.py`):

   ```json
   {
     "hooks": {
       "Stop": [
         { "hooks": [ { "type": "command", "command": "python \"/full/path/to/builds_guard.py\" || python3 \"/full/path/to/builds_guard.py\" || exit 0" } ] }
       ]
     }
   }
   ```

   On Windows, with the script in `C:\Users\First Last\.claude\hooks`, the line is:

   ```json
   { "hooks": [ { "type": "command", "command": "python \"C:/Users/First Last/.claude/hooks/builds_guard.py\" || python3 \"C:/Users/First Last/.claude/hooks/builds_guard.py\" || exit 0" } ] }
   ```

   The command tries `python`, then `python3`. The quotes (written `\"` inside JSON) keep a path with spaces working. Keep `|| exit 0`: if the script cannot start, for example because the path is wrong, Python exits with code 2. For a Stop hook, code 2 means "do not stop", so the chat would be sent back after every reply.

   Check the exact command before you start a chat: see [Test your hook command](#test-your-hook-command).

5. Start a new Claude Code chat. The hook runs at the end of each reply.

### If you never see a reminder

Run `python builds_guard.py --demo` in the hook's folder. Its last lines say whether your settings file was found, which builds log folder it uses, and whether the state file can be written.

The hook stays silent when `builds_guard.local.json` is missing, when `builds_log_dir` is blank, and on any error, such as a settings file that is not valid JSON. In each case it writes one line starting with `builds_guard:` to stderr that says why. Run it by hand (below) to see that line.

### Try it by hand (bash or zsh)

This feeds the hook a fake transcript, the way Claude Code does. It needs a bash or zsh terminal (macOS, Linux, Git Bash or WSL) and the settings file from Install step 2. In Windows PowerShell or the Command Prompt, use `--demo` instead: those shells quote or save these lines differently, and the hook then prints nothing.

```
echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Edit","input":{"file_path":"/proj/a.py"}},{"type":"tool_use","name":"Edit","input":{"file_path":"/proj/b.py"}}]}}' > t.jsonl
echo '{"session_id":"test","transcript_path":"t.jsonl"}' | python builds_guard.py
```

It prints `{"decision": "block", "reason": "..."}` with the reminder. Run the second line again and it prints nothing, because it has already reminded about this batch. Delete `builds_guard_state.json` to reset. If it prints nothing the first time, read the `builds_guard:` line it wrote.

### Test your hook command

This runs the same command Claude Code will run, with the same quotes, so a wrong path or a missing Python shows up now and not in a chat. Use bash or zsh (on Windows, Git Bash, which Claude Code itself needs). First make the fake transcript `t.jsonl` from [Try it by hand](#try-it-by-hand-bash-or-zsh), then paste the `command` text from your `settings.json`, with each `\"` written as `"`, between the brackets. The brackets run it in a sub-shell, so its `exit 0` does not close your terminal:

```
echo '{"session_id":"cmdtest","transcript_path":"t.jsonl"}' | ( python "/full/path/to/builds_guard.py" || python3 "/full/path/to/builds_guard.py" || exit 0 )
```

Good: it prints `{"decision": "block", "reason": "..."}`. If it prints `can't open file`, the path is wrong. If it prints `command not found` twice, Python is not on the PATH. If it prints nothing, read the `builds_guard:` line it wrote, or run `--demo`. Delete `builds_guard_state.json` afterwards, or use a new `session_id` for each try.

## Settings

Read from `builds_guard.local.json` next to the script, or from the file named in the `BUILDS_GUARD_CONFIG` environment variable.

| Key | Meaning |
| --- | --- |
| `builds_log_dir` | Full path of the folder holding your builds log, for example `C:/Users/you/Builds Log` or `/home/you/builds-log`. `~` and environment variables such as `$HOME` or `%USERPROFILE%` also work (`~/builds-log`). In JSON, write each backslash twice (`C:\\Users\\you\\Builds Log`) or use forward slashes. Required: if blank, the hook does nothing. |
| `owner_name` | Your name, used in the reminder ("<name>'s rule"). |
| `pronoun` | `his`, `her` or `their`, used in the reminder text. |
| `min_files` | Files that must change before a reminder (default 2). |
| `extra_skip_patterns` | List of regular expressions (not file patterns like `*.tmp`) for extra paths that never count as project work, for example `["\\.log$", "node_modules"]`. Letter case is ignored. An entry that is not a valid regular expression is skipped, with a note on stderr. Keep them simple: each one runs on every edited path, and a nested repeat like `(a+)+$` can take seconds. |
| `state_file` | Where reminders are remembered. Blank means `builds_guard_state.json` next to the script, so that folder must be writable. `~` and environment variables work here too. Use a full path: a relative one is read from the folder the chat runs in, so each project would get its own state file. |
| `claude_doc_title` | Optional, advanced. If you also list your builds in a document that Claude edits through a tool, its title. The reminder names it. |
| `claude_doc_id` | Optional, advanced. Text from that document's link. A subagent call whose request mentions it counts as updating the log. |
| `claude_doc_tool_id` | Optional, advanced. Part of the name of the tool that edits that document. Any call to that tool counts as updating the log. |

Leave the three advanced settings blank if your builds log is only a folder of files.

## Limits

- It only sees file edits the chat itself made through Claude Code's edit tools (Edit, Write, MultiEdit, NotebookEdit). Files changed by shell commands or by subagents are not counted.
- It reads the last 3 MB of the transcript, so in very long chats the oldest edits are ignored.
- The reminder text assumes you have asked Claude to keep a builds log. The hook does not write the log itself.

## Tests

From the repository folder:

```
python -m unittest discover -s tests
```

## Publishing tool (optional, for maintainers)

`tools/publish_public.py` is the author's helper for publishing a clean public copy of a private repository. You do not need it to use the hook, and the hook's tests do not use it.

It needs Python 3.10 or newer, `git`, the GitHub CLI `gh`, [gitleaks](https://github.com/gitleaks/gitleaks) (a scanner for leaked keys; versions before 8.19 are used through `gitleaks detect`) and a GitHub `origin` remote. It reads private control files that are never published: `.publicignore` (files left out), `.publicreplace` (text swapped in the copy only), `.publiccheck` (words and paths that block a publish) and `.publicname` (the public repo's name).

Dry run: `python tools/publish_public.py` (add `--out DIR` to keep the clean copy). Other modes: `--check-public`, `--publish`, `--release vX.Y.Z file...`, `--fresh-history`; `--help` explains them.
Its tests: `python -m unittest discover -s tools`. Without gitleaks installed, 2 of them are skipped.
