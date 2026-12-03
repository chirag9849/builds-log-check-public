"""Stop hook: make sure a Claude Code chat that built or changed something updates your builds log.

The hook reads the chat's own transcript (no model call). If the chat edited at least `min_files` project
files since the builds log was last updated, it sends the chat back once with a reminder; the chat decides
whether the change was notable. It never blocks twice in a row, reminds at most once per batch of edits,
and lets the turn end on any error or missing setting.

Settings come from `builds_guard.local.json` next to this script (see `builds_guard.example.json`),
or from the file named in the BUILDS_GUARD_CONFIG environment variable.

`python builds_guard.py --demo` shows the reminder for a made-up chat and checks your settings.
`--version` prints the version and `--help` the usage.
"""
import json
import os
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

__version__ = "0.1.2"
HERE = Path(__file__).resolve().parent
TAIL_BYTES = 3_000_000
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
DEFAULTS = {
    "owner_name": "the owner",         # used as "<owner_name>'s rule" in the reminder
    "pronoun": "their",                # his / her / their
    "builds_log_dir": "",              # folder holding your builds log; blank = hook does nothing
    "claude_doc_title": "",            # title of the Claude Doc that lists your builds (optional)
    "claude_doc_id": "",               # id in that doc's link (optional)
    "claude_doc_tool_id": "",          # id of the docs tool server whose calls count as updating the doc (optional)
    "extra_skip_patterns": [],         # extra regexes for paths that never count as project work
    "min_files": 2,
    "state_file": "",                  # blank = builds_guard_state.json next to this script
}


def read_text(path):
    """A small text file as Windows tools save it: UTF-8 with or without a byte order mark, or UTF-16 with one
    (Windows PowerShell 5.1 and Notepad can write both)."""
    raw = Path(path).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def expand_path(value):
    """`~` and environment variables (`$HOME`, `%USERPROFILE%`) in a path setting, as the tools write full paths."""
    return os.path.expandvars(os.path.expanduser(str(value).strip())) if value else ""


TEXT_KEYS = ("owner_name", "pronoun", "builds_log_dir", "claude_doc_title", "claude_doc_id", "claude_doc_tool_id",
             "state_file")


class SettingsError(Exception):
    """A problem with the settings file, explained in plain words."""


def settings_path():
    return Path(os.environ.get("BUILDS_GUARD_CONFIG") or HERE / "builds_guard.local.json")


def load_settings():
    path = settings_path()
    settings = dict(DEFAULTS)
    if path.exists():
        try:
            loaded = json.loads(read_text(path))
        except ValueError as e:
            raise SettingsError(f"{path} is not valid JSON ({e}). In Windows paths use forward slashes or double "
                                f"backslashes, for example C:/Users/you/Builds Log.") from None
        if not isinstance(loaded, dict):
            raise SettingsError(f"{path} must hold one JSON object, like the example file.")
        settings.update(loaded)
    for key in TEXT_KEYS:
        value = settings[key]
        if value is None:
            settings[key] = ""
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            settings[key] = str(value)  # a doc id typed as a number
        elif not isinstance(value, str):
            raise SettingsError(f"{key} in {path} must be text in quotes, like the example file, "
                                f"not {type(value).__name__} {json.dumps(value)[:60]}.")
    for key in ("owner_name", "pronoun"):
        if not str(settings[key] or "").strip():
            settings[key] = DEFAULTS[key]  # a blank name never gives "'s rule"
    for key in ("builds_log_dir", "state_file"):
        if any(ord(c) < 32 for c in str(settings[key] or "")):
            # "C:\builds" with single backslashes is valid JSON, but "\b" becomes a control character
            raise SettingsError(f"{key} in {path} holds a control character, so a backslash in it was read as an "
                                f"escape (\\b, \\n, \\t). In Windows paths use forward slashes or double "
                                f"backslashes, for example C:/Users/you/Builds Log.")
        settings[key] = expand_path(settings[key])
    try:
        settings["min_files"] = int(settings["min_files"])
    except (TypeError, ValueError):
        sys.stderr.write(f"builds_guard: min_files {settings['min_files']!r} is not a number, so "
                         f"{DEFAULTS['min_files']} is used\n")
        settings["min_files"] = DEFAULTS["min_files"]
    return settings


SEP = r"[\\/]"  # a forward slash or a backslash, so Windows and Linux paths both match


def norm_path(p):
    """Lower-case, forward slashes, no trailing slash: for comparing paths."""
    return str(p).replace(chr(92), "/").rstrip("/").lower()


def user_patterns(value):
    """The extra_skip_patterns setting as compiled regular expressions. A single string counts as a list of one.
    A blank entry is skipped (it would match every path), and so is one that is not a regular expression,
    such as the file pattern "*.tmp": a note on stderr names it and the rest keep working."""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        sys.stderr.write("builds_guard: ignored extra_skip_patterns (it should be a list of regular expressions)\n")
        return []
    compiled = []
    for p in value:
        if not p:
            continue
        try:
            compiled.append(re.compile(p, re.I))
        except (re.error, TypeError):
            sys.stderr.write(f"builds_guard: ignored extra_skip_patterns entry {p!r} (not a regular expression)\n")
    return compiled


def build_patterns(s):
    # Not project work: scratch folders, temp files, Claude's own memory, notes files, docs.
    parts = [SEP + r"(temp|tmp)" + SEP + r"claude[^\\/]*" + SEP]
    parts += [SEP + r"\.claude" + SEP + r"projects" + SEP]
    parts += [SEP + r"(RULES|PROGRESS|TESTS|CLAUDE|README|MEMORY|LOG)\.md$", SEP + r"docs" + SEP]
    # Each user pattern is compiled on its own, so one with its own flags, like (?i), cannot break the rest.
    regexes = [re.compile("|".join(parts), re.I)] + user_patterns(s["extra_skip_patterns"])

    def skip(path):
        return any(r.search(path) for r in regexes)

    log_dir = norm_path(s["builds_log_dir"])

    def in_log(path):
        # True only for files inside the builds log folder itself, not for any path that shares its name.
        return bool(log_dir) and (norm_path(path) + "/").startswith(log_dir + "/")

    hints = [h for h in (s["claude_doc_title"], s["claude_doc_id"]) if h]
    doc_hint = re.compile("|".join(re.escape(h) for h in hints), re.I) if hints else None
    return skip, in_log, doc_hint


def tool_uses(transcript_path, as_v010=False):
    """(name, input, id) of each tool call in the main chat, from the transcript's last TAIL_BYTES.

    Lines are split at "\n" only: Claude Code writes U+2028, U+2029 and U+0085 raw inside JSON strings, and
    str.splitlines() would cut such a line in two and lose that edit. An input that is not an object counts as
    empty, so one odd tool call cannot turn the check off. as_v010 reads the way 0.1.0 did (v010_key only)."""
    with open(transcript_path, "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - TAIL_BYTES))
        text = f.read().decode("utf-8", "replace")
        lines = text.splitlines() if as_v010 else text.split("\n")
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue  # a stray list or number line is not a message
        msg = d.get("message")
        if d.get("type") != "assistant" or not isinstance(msg, dict) or d.get("isSidechain"):
            continue
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                args = block.get("input") or {}
                if not as_v010 and not isinstance(args, dict):
                    args = {}
                yield block.get("name") or "", args, str(block.get("id") or "")


def pending_files(transcript_path, s):
    """Project files edited since the builds log or the Claude Doc was last updated.

    Returns (files, batch). batch is the id of the edit that last added a new file to the list, or "" when the
    transcript has no ids. It names this batch of edits, so a later batch of the same files gets its own reminder.
    """
    skip, in_log, doc_hint = build_patterns(s)
    tool_id = s["claude_doc_tool_id"]
    files, seen, batch = [], set(), ""
    for name, args, use_id in tool_uses(transcript_path):
        path = str(args.get("file_path") or args.get("notebook_path") or "")
        text = json.dumps(args)[:4000]
        logged = (name in EDIT_TOOLS and in_log(path)) or (bool(tool_id) and tool_id in name) or \
            (name == "Agent" and doc_hint is not None and doc_hint.search(text))
        if logged:
            files, seen, batch = [], set(), ""
        elif name in EDIT_TOOLS and path and not skip(path):
            if norm_path(path) not in seen:  # C:\proj\a.py and c:/proj/a.py are one file; the first spelling is shown
                seen.add(norm_path(path))
                files.append(path)
                batch = use_id
    return files, batch


NAME_MAX = 100  # characters of one file name shown in the reminder


def file_name(path):
    """The last part of a path, split at either kind of slash, so a Windows transcript read elsewhere shows a.py.

    The name comes from the transcript, so it is made safe for the reminder text the chat reads: control and
    line-break characters become "?" and a very long name is cut, so a file name cannot add lines of its own."""
    name = re.split(r"[\\/]", str(path).rstrip("\\/"))[-1] or str(path)
    name = "".join("?" if unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp") else c
                   for c in name)
    return name if len(name) <= NAME_MAX else name[:NAME_MAX - 3] + "..."


def batch_key(files, batch):
    """What the state file remembers for a chat. The batch id alone when there is one: then an old edit that
    slides out of the transcript tail changes nothing. Without ids (a hand-made transcript), count and last file."""
    return batch or legacy_key(files)


def legacy_key(files):
    """The key versions before 0.1.2 saved: count and last file. Still accepted, so a chat that the old version
    already reminded is not reminded again about the same edits after an update."""
    return f"{len(files)}:{files[-1]}"


def v010_key(transcript_path, s):
    """The key version 0.1.0 would have saved for this transcript, or "". 0.1.0 counted notes files, docs and
    temp files too (its skip patterns never matched) and reset the count on any path naming the log folder. A chat
    it reminded, then left open across the update, must not be reminded again about the same edits. Only read
    when the state holds an older key for this chat; nothing is ever saved in this form."""
    try:
        bar = r"(\|/)"  # 0.1.0's pattern: a literal "|/", so these rules never matched; kept so the key is the same
        parts = [bar + r"(temp|tmp)" + bar + "claude" + bar] + [p for p in s["extra_skip_patterns"] or [] if p]
        parts += [bar + r"\.claude" + bar + "projects" + bar]
        log_name = Path(str(s["builds_log_dir"]).rstrip(chr(92) + "/")).name
        log_name = re.split(r"[\\/]", log_name)[-1]  # a Windows path read elsewhere: the last part, as on Windows
        parts += [re.escape(log_name), bar + r"(RULES|PROGRESS|TESTS|CLAUDE|README|MEMORY|LOG)\.md$", bar + "docs" + bar]
        skip, log_path = re.compile("|".join(parts), re.I), re.compile(re.escape(log_name), re.I)
        hints = [h for h in (s["claude_doc_title"], s["claude_doc_id"]) if h]
        doc_hint = re.compile("|".join(re.escape(h) for h in hints), re.I) if hints else None
        tool_id, files = s["claude_doc_tool_id"], []
        for name, args, _ in tool_uses(transcript_path, as_v010=True):
            path = str(args.get("file_path") or args.get("notebook_path") or "")
            text = json.dumps(args)[:4000]
            if (name in EDIT_TOOLS and log_path.search(path)) or (bool(tool_id) and tool_id in name) or \
                    (name == "Agent" and doc_hint is not None and doc_hint.search(text)):
                files = []
            elif name in EDIT_TOOLS and path and not skip.search(path) and path not in files:
                files.append(path)
        return legacy_key(files) if files else ""
    except Exception:
        return ""  # 0.1.0 stayed silent on any error, so it saved nothing to match


def load_state(state_path):
    """The remembered reminders. A missing, unreadable or damaged file counts as empty, so it never turns the hook off."""
    try:
        state = json.loads(read_text(state_path))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def save_state(state_path, state):
    """Write to a temporary file, then swap it in, so two chats ending at once never leave a half-written file.
    Returns False when other hooks kept the file busy the whole time: the folder is writable, so the reminder
    still goes out, and at worst this chat is reminded about the batch once more."""
    tmp = state_path.with_name(f"{state_path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(state), encoding="utf-8")
        for attempt in range(25):
            try:
                os.replace(tmp, state_path)
                return True
            except PermissionError:  # Windows refuses the swap while another hook has the file open
                time.sleep(0.02)
        sys.stderr.write(f"builds_guard: {state_path} stayed busy, so this reminder was not recorded\n")
        return False
    finally:
        try:
            tmp.unlink()  # only still there if the swap failed
        except OSError:
            pass


def record(state_path, state, sid, key):
    """Remember the reminder for this chat. Other chats ending at the same moment save the same file, and the last
    save wins, so read it back: if another chat's save dropped this entry, merge it into the newer file and save
    again (a few tries). Without this, 8 chats ending at once kept about 4 to 7 of their 8 entries."""
    for attempt in range(8):
        state.pop(sid, None)  # put this chat last, so pruning drops the chats not seen for longest
        state[sid] = key
        if len(state) > 500:
            state = dict(list(state.items())[-300:])
        if not save_state(state_path, state):
            return
        for wait in (0.01, 0.05):  # let saves that started at the same time land first, then look twice
            time.sleep(wait + random.random() * 0.03)
            state = load_state(state_path)
            if state.get(sid) != key:
                break
        else:
            return


def state_file_path(s):
    return Path(s["state_file"]) if s["state_file"] else HERE / "builds_guard_state.json"


def reminder(s, data):
    """The reminder for this Stop event, or None. Records it in the state file, so each batch is reminded once."""
    if data.get("stop_hook_active") or not data.get("transcript_path"):
        return None  # never block twice in a row
    files, batch = pending_files(data["transcript_path"], s)
    if not files or len(files) < s["min_files"]:
        return None
    state_path = state_file_path(s)
    state = load_state(state_path)
    sid = str(data.get("session_id") or "?")
    key = batch_key(files, batch)
    saved = state.get(sid)
    older = ":" in str(saved or "")  # a "count:last file" key; tool call ids hold no colon
    if saved in (key, legacy_key(files)) or (older and saved == v010_key(data["transcript_path"], s)):
        return None  # already reminded about this batch of edits (by this version or an older one)
    record(state_path, state, sid, key)
    names = ", ".join(file_name(p) for p in files[-4:])
    who, his = s["owner_name"], s["pronoun"]
    him = {"his": "him", "her": "her"}.get(his, "them")
    doc = f"the Claude Doc \"{s['claude_doc_title']}\" and " if s["claude_doc_title"] else ""
    return (f"Builds log check ({who}'s rule): this chat changed {len(files)} project files ({names}) since "
            f"{his} builds log was last updated. If this was a notable build, improvement or install, update "
            f"{doc}the matching file in "
            f"{s['builds_log_dir']} now, as {his} CLAUDE.md says, and tell {him} in one line. If it was "
            f"only a small tweak, a test, or debugging that changed nothing lasting, just end your turn.")


def run_hook():
    """What Claude Code runs: read the Stop event on stdin, print a block decision when a reminder is due."""
    try:
        s = load_settings()
        if not s["builds_log_dir"]:
            path = settings_path()
            why = "builds_log_dir is blank in" if path.exists() else "no settings file at"
            sys.stderr.write(f"builds_guard: off: {why} {path}\n")
            return 0  # not configured: stay quiet
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        if not isinstance(data, dict):
            raise ValueError("the event on stdin is not a JSON object")
        reason = reminder(s, data)
        if reason:
            sys.stdout.write(json.dumps({"decision": "block", "reason": reason}))
    except Exception as e:
        # Never trap a chat because of this check. Say why on stderr: a run by hand shows it, and Claude Code
        # does not pass the stderr of a hook that exits with 0 to the chat.
        why = str(e) if isinstance(e, SettingsError) else f"{type(e).__name__}: {e}"
        sys.stderr.write(f"builds_guard: skipped: {why}\n")
    return 0


DEMO_HOME = "C:/Users/sam" if os.name == "nt" else "/home/sam"  # a made-up user: the demo touches no real files


def demo():
    """Run the check on a made-up chat in a temporary folder, then report on the real settings file."""
    import tempfile
    print(f"builds_guard {__version__} demo\n")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        transcript = t / "transcript.jsonl"
        edits = [DEMO_HOME + "/my-project/app.py", DEMO_HOME + "/my-project/utils.py"]
        transcript.write_text("\n".join(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"toolu_demo_{i}", "name": "Edit", "input": {"file_path": p}}]}})
            for i, p in enumerate(edits)), encoding="utf-8")
        s = dict(DEFAULTS, owner_name="Sam", builds_log_dir=DEMO_HOME + "/Builds Log", state_file=str(t / "state.json"))
        event = {"session_id": "demo", "transcript_path": str(transcript)}
        print("A made-up chat edited 2 files: app.py and utils.py.")
        print("At the end of its reply, Claude Code runs this hook. The hook answers:\n")
        print(json.dumps({"decision": "block", "reason": reminder(s, event)}, indent=2))
        print("\nClaude Code gives the reason to the chat, which then updates the log or ends its turn.")
        again = reminder(s, event)
        print("Same edits at the next reply: " + ("reminded again (unexpected)." if again else
                                                  "no reminder, because it already reminded about them."))
    print(settings_report())
    return 0


def settings_report():
    """Plain words on the real settings file: found or not, the builds log folder, and the state file's folder."""
    path = settings_path()
    lines = [f"\nYour settings file: {path}"]
    try:
        real = load_settings()
        build_patterns(real)  # notes any extra_skip_patterns entry that will be ignored
    except Exception as e:
        why = str(e) if isinstance(e, SettingsError) else f"{type(e).__name__}: {e}"
        return "\n".join(lines + [f"  It could not be read: {why}", "  The hook stays silent until this is fixed."])
    if not path.exists():
        return "\n".join(lines + ["  Not found. Copy builds_guard.example.json to that name and set builds_log_dir.",
                                   "  Until then the hook stays silent."])
    if not real["builds_log_dir"]:
        return "\n".join(lines + ["  Found, but builds_log_dir is blank, so the hook stays silent."])
    log_dir = real["builds_log_dir"]
    lines.append(f"  Found. Builds log folder: {log_dir}" +
                 ("" if os.path.isdir(log_dir) else " (this folder does not exist yet)"))
    state_dir = state_file_path(real).parent
    if not state_dir.is_dir():
        lines.append(f"  The state file's folder does not exist: {state_dir}. The hook stays silent until it does.")
    elif not os.access(state_dir, os.W_OK):
        lines.append(f"  The state file's folder is not writable: {state_dir}. The hook stays silent until it is.")
    else:
        lines.append(f"  State file: {state_file_path(real)} (its folder is writable)")
    return "\n".join(lines)


def usage():
    return (f"builds_guard {__version__}: a Claude Code Stop hook that reminds a chat to update your builds log.\n"
            f"Claude Code runs it at the end of each reply and sends the event as JSON on stdin.\n\n"
            f"  python builds_guard.py --demo      show the reminder for a made-up chat and check your settings\n"
            f"  python builds_guard.py --version   print the version\n"
            f"  python builds_guard.py --help      print this text\n\n"
            f"Settings file: {settings_path()}\n")


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ["--demo"]:
        return demo()
    if args in (["--help"], ["-h"]):
        sys.stdout.write(usage())
        return 0
    if args == ["--version"]:
        print(f"builds_guard {__version__}")
        return 0
    if args:
        # Versions before 0.1.2 ignored arguments and ran the check, so a hook command with extra words keeps
        # working: note them and carry on. Exit code 2 from a Stop hook would block the chat, so never use it.
        sys.stderr.write(f"builds_guard: ignored unknown argument: {' '.join(args)}\n")
    if sys.stdin is None or sys.stdin.isatty():
        sys.stderr.write(usage())  # started by hand with no input: explain instead of waiting for it
        return 0
    return run_hook()


if __name__ == "__main__":
    sys.exit(main())
