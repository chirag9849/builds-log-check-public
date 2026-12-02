import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "builds_guard.py"


def edit(path):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Write", "input": {"file_path": path}}]}}


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.state = self.tmp / "state.json"
        self.cfg = self.tmp / "cfg.json"
        self.cfg.write_text(json.dumps({"owner_name": "Test", "pronoun": "their",
                                        "builds_log_dir": "C:/x/Builds Log",
                                        "state_file": str(self.state)}))
        self.tr = self.tmp / "t.jsonl"
        self.tr.write_text("\n".join(json.dumps(edit(p)) for p in ("C:/proj/a.py", "C:/proj/b.py")))

    def run_hook(self, cfg=None, session="s1"):
        env = dict(os.environ, BUILDS_GUARD_CONFIG=str(cfg or self.cfg))
        inp = json.dumps({"session_id": session, "transcript_path": str(self.tr)})
        r = subprocess.run([sys.executable, str(SCRIPT)], input=inp.encode(), capture_output=True, env=env)
        self.assertEqual(r.returncode, 0)
        return r.stdout.decode()

    def test_reminds_once_then_quiet(self):
        out = json.loads(self.run_hook())
        self.assertEqual(out["decision"], "block")
        self.assertIn("2 project files", out["reason"])
        self.assertEqual(self.run_hook(), "")

    def test_log_update_resets(self):
        with open(self.tr, "a") as f:
            f.write("\n" + json.dumps(edit("C:/x/Builds Log/app.md")))
        self.assertEqual(self.run_hook(), "")

    def test_missing_settings_fail_open(self):
        self.assertEqual(self.run_hook(cfg=self.tmp / "none.json"), "")  # blank defaults: quiet
        bad = self.tmp / "bad.json"
        bad.write_text("{not json")
        self.assertEqual(self.run_hook(cfg=bad), "")

    def test_bad_input_fail_open(self):
        env = dict(os.environ, BUILDS_GUARD_CONFIG=str(self.cfg))
        r = subprocess.run([sys.executable, str(SCRIPT)], input=b"garbage", capture_output=True, env=env)
        self.assertEqual((r.returncode, r.stdout), (0, b""))


    def write_edits(self, *paths):
        self.tr.write_text("\n".join(json.dumps(edit(p)) for p in paths))

    def test_notes_and_docs_do_not_count(self):
        # README.md, CLAUDE.md and docs/ edits never count, with either kind of slash.
        self.write_edits("C:/proj/README.md", "C:\\proj\\CLAUDE.md", "/home/u/proj/docs/guide.md",
                         "C:\\proj\\docs\\x.md", "/home/u/proj/LOG.md")
        self.assertEqual(self.run_hook(), "")

    def test_one_real_file_plus_notes_is_quiet(self):
        self.write_edits("C:/proj/a.py", "C:/proj/README.md")
        self.assertEqual(self.run_hook(), "")

    def test_temp_and_memory_do_not_count(self):
        self.write_edits("C:\\Users\\u\\AppData\\Local\\Temp\\claude\\x.py", "/tmp/claude-0/s/y.py",
                         "C:/Users/u/.claude/projects/p/memory.py")
        self.assertEqual(self.run_hook(), "")

    def test_backslash_log_update_resets(self):
        self.write_edits("C:/proj/a.py", "C:/proj/b.py", "C:\\x\\builds log\\app.md")
        self.assertEqual(self.run_hook(), "")

    def test_shared_folder_name_is_not_the_log(self):
        # A project whose path merely contains the log folder's name is still project work.
        cfg = self.tmp / "cfg2.json"
        cfg.write_text(json.dumps({"builds_log_dir": "/home/u/log", "state_file": str(self.state)}))
        self.write_edits("/home/u/builds-log-check/a.py", "/home/u/builds-log-check/b.py")
        self.assertIn("block", self.run_hook(cfg=cfg))


if __name__ == "__main__":
    unittest.main()
