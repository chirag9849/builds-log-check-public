"""Stop hook: make sure a Claude Code chat that built or changed something updates your builds log.

The hook reads the chat's own transcript (no model call). If the chat edited at least `min_files` project
files since the builds log was last updated, it sends the chat back once with a reminder; the chat decides
whether the change was notable. It never blocks twice in a row, reminds at most once per batch of edits,
and lets the turn end on any error or missing setting.

Settings come from `builds_guard.local.json` next to this script (see `builds_guard.example.json`),
or from the file named in the BUILDS_GUARD_CONFIG environment variable.
"""
import json
import os
import re
import sys
from pathlib import Path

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


def load_settings():
    path = Path(os.environ.get("BUILDS_GUARD_CONFIG") or HERE / "builds_guard.local.json")
    settings = dict(DEFAULTS)
    if path.exists():
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    return settings


SEP = r"[\\/]"  # a forward slash or a backslash, so Windows and Linux paths both match


def norm_path(p):
    """Lower-case, forward slashes, no trailing slash: for comparing paths."""
    return str(p).replace(chr(92), "/").rstrip("/").lower()


def build_patterns(s):
    # Not project work: scratch folders, temp files, Claude's own memory, notes files, docs.
    parts = [SEP + r"(temp|tmp)" + SEP + r"claude[^\\/]*" + SEP]
    parts += [p for p in s["extra_skip_patterns"] if p]
    parts += [SEP + r"\.claude" + SEP + r"projects" + SEP]
    parts += [SEP + r"(RULES|PROGRESS|TESTS|CLAUDE|README|MEMORY|LOG)\.md$", SEP + r"docs" + SEP]
    log_dir = norm_path(s["builds_log_dir"])

    def in_log(path):
        # True only for files inside the builds log folder itself, not for any path that shares its name.
        return bool(log_dir) and (norm_path(path) + "/").startswith(log_dir + "/")

    hints = [h for h in (s["claude_doc_title"], s["claude_doc_id"]) if h]
    doc_hint = re.compile("|".join(re.escape(h) for h in hints), re.I) if hints else None
    return re.compile("|".join(parts), re.I), in_log, doc_hint


def tool_uses(transcript_path):
    with open(transcript_path, "rb") as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - TAIL_BYTES))
        lines = f.read().decode("utf-8", "replace").splitlines()
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        msg = d.get("message") if isinstance(d, dict) else None
        if d.get("type") != "assistant" or not isinstance(msg, dict) or d.get("isSidechain"):
            continue
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block.get("name") or "", block.get("input") or {}


def pending_files(transcript_path, s):
    """Project files edited since the builds log or the Claude Doc was last updated."""
    skip, in_log, doc_hint = build_patterns(s)
    tool_id = s["claude_doc_tool_id"]
    files = []
    for name, args in tool_uses(transcript_path):
        path = str(args.get("file_path") or args.get("notebook_path") or "")
        text = json.dumps(args)[:4000]
        logged = (name in EDIT_TOOLS and in_log(path)) or (bool(tool_id) and tool_id in name) or \
            (name == "Agent" and doc_hint is not None and doc_hint.search(text))
        if logged:
            files = []
        elif name in EDIT_TOOLS and path and not skip.search(path):
            if path not in files:
                files.append(path)
    return files


def main():
    try:
        s = load_settings()
        if not s["builds_log_dir"]:
            return 0  # not configured: stay quiet
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        if data.get("stop_hook_active") or not data.get("transcript_path"):
            return 0
        files = pending_files(data["transcript_path"], s)
        if len(files) < int(s["min_files"]):
            return 0
        state_path = Path(s["state_file"]) if s["state_file"] else HERE / "builds_guard_state.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        sid = str(data.get("session_id") or "?")
        key = f"{len(files)}:{files[-1]}"
        if state.get(sid) == key:
            return 0  # already reminded about this batch of edits
        state[sid] = key
        if len(state) > 500:
            state = dict(list(state.items())[-300:])
        state_path.write_text(json.dumps(state), encoding="utf-8")
        names = ", ".join(Path(p).name for p in files[-4:])
        who, his = s["owner_name"], s["pronoun"]
        him = {"his": "him", "her": "her"}.get(his, "them")
        doc = f"the Claude Doc \"{s['claude_doc_title']}\" and " if s["claude_doc_title"] else ""
        reason = (f"Builds log check ({who}'s rule): this chat changed {len(files)} project files ({names}) since "
                  f"{his} builds log was last updated. If this was a notable build, improvement or install, update "
                  f"{doc}the matching file in "
                  f"{s['builds_log_dir']} now, as {his} CLAUDE.md says, and tell {him} in one line. If it was "
                  f"only a small tweak, a test, or debugging that changed nothing lasting, just end your turn.")
        sys.stdout.write(json.dumps({"decision": "block", "reason": reason}))
    except Exception:
        return 0  # never trap a chat because of this check
    return 0


if __name__ == "__main__":
    sys.exit(main())
