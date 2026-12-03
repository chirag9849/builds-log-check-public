"""An install made with version 0.1.0 or 0.1.1 keeps working after an update to this version.

Each test uses files in the exact form the older versions wrote or documented: a settings file with every key
filled in, a state file whose keys are "count:last file", and the hook command "python path/to/builds_guard.py"
with no quotes and no fallback.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "builds_guard.py"

# The reminder exactly as versions 0.1.0 and 0.1.1 worded it, for the settings below.
OLD_WORDING = ("Builds log check (Pat's rule): this chat changed 2 project files (a.py, b.py) since his builds log "
               "was last updated. If this was a notable build, improvement or install, update the Claude Doc "
               "\"My builds list\" and the matching file in D:\\proj\\Builds Log now, as his CLAUDE.md says, and "
               "tell him in one line. If it was only a small tweak, a test, or debugging that changed nothing "
               "lasting, just end your turn.")


def edit(path, use_id):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": use_id, "name": "Edit", "input": {"file_path": path}}]}}


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.hooks = self.tmp / "hooks"
        self.hooks.mkdir()
        shutil.copy(SCRIPT, self.hooks / "builds_guard.py")
        # A settings file as an owner of 0.1.0 filled it in: every key set, no newline at the end.
        (self.hooks / "builds_guard.local.json").write_text(json.dumps({
            "owner_name": "Pat", "pronoun": "his", "builds_log_dir": "D:\\proj\\Builds Log",
            "claude_doc_title": "My builds list", "claude_doc_id": "doc-123", "claude_doc_tool_id": "",
            "extra_skip_patterns": ["scratch-workspaces"], "min_files": 2, "state_file": ""}, indent=2),
            encoding="utf-8")
        self.tr = self.tmp / "t.jsonl"
        self.tr.write_text("\n".join(json.dumps(edit(p, f"toolu_{i}")) for i, p in
                                     enumerate(["D:\\proj\\a.py", "D:\\proj\\b.py"])), encoding="utf-8")
        self.state = self.hooks / "builds_guard_state.json"

    def run_old_command(self, session="s1", extra=""):
        """The hook command from the 0.1.0 README: python and the path, no quotes, no fallback, run by a shell."""
        env = dict(os.environ)
        env.pop("BUILDS_GUARD_CONFIG", None)
        cmd = f"{sys.executable} {self.hooks / 'builds_guard.py'}{extra}"
        event = json.dumps({"session_id": session, "transcript_path": str(self.tr), "stop_hook_active": False})
        r = subprocess.run(cmd, shell=True, input=event.encode(), capture_output=True, env=env, cwd=str(self.tmp))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.decode()

    def test_old_settings_give_the_old_wording(self):
        out = self.run_old_command()
        self.assertEqual(json.loads(out), {"decision": "block", "reason": OLD_WORDING})
        self.assertTrue(out.startswith('{"decision": "block", "reason": '))  # same compact JSON as before

    def test_chat_reminded_by_the_old_version_is_not_reminded_again(self):
        # The state file as 0.1.0 wrote it: json.dumps of {session: "count:last file"}, plus other chats.
        old = {"other": "3:D:\\x\\c.py", "s1": "2:D:\\proj\\b.py"}
        self.state.write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(self.run_old_command(), "")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), old)  # left as it was

    def test_new_edits_after_an_old_reminder_still_remind(self):
        self.state.write_text(json.dumps({"s1": "2:D:\\proj\\b.py"}), encoding="utf-8")
        with open(self.tr, "a", encoding="utf-8") as f:
            f.write("\n" + json.dumps(edit("D:\\proj\\c.py", "toolu_9")))
        self.assertIn("3 project files", json.loads(self.run_old_command())["reason"])
        self.assertEqual(self.run_old_command(), "")  # and only once
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["s1"], "toolu_9")

    def write_transcript(self, paths):
        self.tr.write_text("\n".join(json.dumps(edit(p, f"toolu_{i}")) for i, p in enumerate(paths)),
                           encoding="utf-8")

    def test_old_reminder_that_counted_notes_files_is_not_repeated(self):
        # 0.1.0's skip rules never matched, so it counted PROGRESS.md and README.md and saved "4:...". This version
        # skips them (2 files, key "2:b.py"), but a chat 0.1.0 already reminded must not be reminded again.
        self.write_transcript(["D:\\proj\\a.py", "D:\\proj\\b.py", "D:\\proj\\PROGRESS.md",
                               "D:\\proj\\README.md"])
        old = {"s1": "4:D:\\proj\\README.md"}
        self.state.write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(self.run_old_command(), "")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), old)  # left as it was

    def test_new_edits_after_an_old_notes_reminder_still_remind(self):
        self.write_transcript(["D:\\proj\\PROGRESS.md", "D:\\proj\\a.py", "D:\\proj\\b.py"])
        self.state.write_text(json.dumps({"s1": "3:D:\\proj\\b.py"}), encoding="utf-8")
        self.assertEqual(self.run_old_command(), "")
        with open(self.tr, "a", encoding="utf-8") as f:
            f.write("\n" + json.dumps(edit("D:\\proj\\c.py", "toolu_9")))
        self.assertIn("3 project files", json.loads(self.run_old_command())["reason"])
        self.assertEqual(self.run_old_command(), "")  # and only once

    def test_old_reminder_that_lost_an_edit_to_a_line_separator_is_not_repeated(self):
        # 0.1.0 split the transcript with splitlines(), so an edit whose text held U+2028 was lost and it saved
        # "2:c.py". This version sees all 3 files, but a chat 0.1.0 already reminded must not be reminded again.
        lines = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "toolu_0", "name": "Write",
                  "input": {"file_path": "D:\\proj\\a.py", "content": "x\u2028y"}}]}},
                 edit("D:\\proj\\b.py", "toolu_1"), edit("D:\\proj\\c.py", "toolu_2")]
        self.tr.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines), encoding="utf-8")
        old = {"s1": "2:D:\\proj\\c.py"}
        self.state.write_text(json.dumps(old), encoding="utf-8")
        self.assertEqual(self.run_old_command(), "")
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), old)  # left as it was

    def test_an_old_key_for_other_edits_does_not_silence_a_new_batch(self):
        self.write_transcript(["D:\\proj\\PROGRESS.md", "D:\\proj\\a.py", "D:\\proj\\b.py"])
        self.state.write_text(json.dumps({"s1": "2:D:\\proj\\old.py"}), encoding="utf-8")
        self.assertIn("2 project files", json.loads(self.run_old_command())["reason"])

    def test_other_chats_in_an_old_state_file_are_kept(self):
        self.state.write_text(json.dumps({"other": "3:D:\\x\\c.py"}), encoding="utf-8")
        self.assertTrue(self.run_old_command())
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(state["other"], "3:D:\\x\\c.py")

    def test_extra_words_in_the_hook_command_still_run_the_check(self):
        # 0.1.0 ignored arguments. A command with extra words must still remind, not print help.
        self.assertEqual(json.loads(self.run_old_command(extra=" --quiet"))["reason"], OLD_WORDING)

    def test_quiet_cases_print_nothing_on_stdout(self):
        self.assertTrue(self.run_old_command())
        self.assertEqual(self.run_old_command(), "")  # reminded already
        (self.hooks / "builds_guard.local.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.run_old_command(session="s2"), "")  # bad settings: silent, exit code 0


if __name__ == "__main__":
    unittest.main()
