"""Tests for tools/publish_public.py. Uses throwaway temp repos. gh and git push are faked."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish_public as pp  # noqa: E402

# Built at run time so this file never holds a real-looking key or personal path itself.
FAKE_KEY = "gh" + "p_" + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bD1fH3jL5"
AT = "@"  # kept apart so this file holds no email-like text
PERSONAL = "C:\\" + "Users" + "\\" + "SOME" + "BODY\\thing"


# gitleaks is a separate program. Without it, a fake clean scan stands in, and the
# tests that need a real secret scan are skipped.
HAS_GITLEAKS = pp.find_gitleaks() is not None
NEEDS_GITLEAKS = unittest.skipUnless(HAS_GITLEAKS, "gitleaks is not installed")


def norm(data):
    """Line endings to LF, so tests pass on Windows and Linux."""
    return data.replace(b"\r\n", b"\n")


def sh(cwd, *cmd):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)


class FakeRunner:
    """Real git; real gitleaks if installed; fake gh and git push. Records the fakes."""
    def __init__(self, existing=False):
        self.existing = existing
        self.calls = []
        self.snapshots = []

    def __call__(self, cmd, cwd=None, timeout=300):
        if cmd[0] == "gh":
            self.calls.append(list(cmd))
            if cmd[1:3] == ["repo", "view"]:
                return (0, "ok") if self.existing else (1, "not found")
            if cmd[1:3] == ["repo", "clone"]:
                sh(None, "git", "init", "-b", "main", cmd[4])
                with open(os.path.join(cmd[4], "old.txt"), "w") as f:
                    f.write("old")
                sh(cmd[4], "git", "add", "-A")
                sh(cmd[4], "git", "-c", "user.name=t", "-c", "user.email=t.example", "commit", "-m", "old")
                return 0, ""
            if cmd[1:3] == ["repo", "create"]:
                n = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=cwd,
                                   capture_output=True, text=True).stdout.strip()
                self.snapshots.append(int(n))
                return 0, ""
            return 0, ""
        if cmd[0] == "gitleaks" and not HAS_GITLEAKS:
            return 0, "no leaks found (fake scan: gitleaks is not installed)"
        if cmd[:2] == ["git", "push"]:
            self.calls.append(list(cmd))
            return 0, ""
        return pp.default_run(cmd, cwd=cwd, timeout=timeout)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pptest_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        d = self.dir
        sh(d, "git", "init", "-b", "main")
        sh(d, "git", "remote", "add", "origin", "https://github.com/testowner/demo.git")
        self.write("README.md", "hello\n")
        self.write("app.py", "print('hi')\n")
        self.write("PROGRESS.md", "private notes\n")
        self.write(".publicignore", "PROGRESS.md\n.publiccheck\n.publicignore\n")
        self.write(".publiccheck", "# words\nSECRETPERSON\nre:Users[\\\\/]+SOMEBODY\n")
        self.commit()

    def write(self, name, text):
        p = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def commit(self):
        sh(self.dir, "git", "add", "-A")
        sh(self.dir, "git", "-c", "user.name=t", "-c", "user.email=t.example", "commit", "-m", "x")

    def go(self, argv, runner=None, typed="demo"):
        out = []
        r = runner or FakeRunner()
        rc = pp.main(["--repo", self.dir] + argv, run=r, input_fn=lambda _p: typed, out=out.append)
        return rc, "\n".join(out), r


class Tests(Base):
    def test_dry_run_lists_files_and_leaves_out_ignored(self):
        rc, text, r = self.go([])
        self.assertEqual(rc, 0)
        public = text.split("Files left out")[0]
        self.assertIn("README.md", public)
        self.assertIn("app.py", public)
        self.assertNotIn("PROGRESS.md", public)
        left = text.split("Files left out")[1]
        self.assertIn("PROGRESS.md", left)
        self.assertIn(".publiccheck", left)
        self.assertEqual(r.calls, [])

    @NEEDS_GITLEAKS
    def test_fake_key_blocks(self):
        self.write("conf.py", 'token = "%s"\n' % FAKE_KEY)
        self.commit()
        rc, text, _ = self.go([])
        self.assertEqual(rc, 1)
        self.assertIn("gitleaks", text)

    def test_personal_path_blocks(self):
        self.write("notes.txt", "see %s\n" % PERSONAL)
        self.commit()
        rc, text, _ = self.go([])
        self.assertEqual(rc, 1)
        self.assertIn("notes.txt:1", text)

    def test_wrong_confirmation_refuses(self):
        rc, text, r = self.go(["--publish"], typed="nope")
        self.assertEqual(rc, 3)
        self.assertEqual(r.calls, [])

    def test_new_public_repo_is_single_commit(self):
        rc, text, r = self.go(["--publish"])
        self.assertEqual(rc, 0, text)
        create = [c for c in r.calls if c[1:3] == ["repo", "create"]]
        self.assertEqual(len(create), 1)
        self.assertIn("testowner/demo-public", create[0])
        self.assertIn("--public", create[0])
        self.assertEqual(r.snapshots, [1])

    def test_existing_public_repo_updates(self):
        rc, text, r = self.go(["--publish"], runner=FakeRunner(existing=True))
        self.assertEqual(rc, 0, text)
        self.assertFalse([c for c in r.calls if c[1:3] == ["repo", "create"]])
        self.assertTrue([c for c in r.calls if c[:2] == ["git", "push"]])
        self.assertNotIn("--force", sum(r.calls, []))

    def test_dirty_tree_refuses(self):
        self.write("app.py", "changed\n")
        rc, text, r = self.go(["--publish"])
        self.assertEqual(rc, 2)
        self.assertIn("uncommitted", text)
        self.assertEqual(r.calls, [])

    def test_release(self):
        rc, text, r = self.go(["--release", "v1.0.0", "a.zip"])
        self.assertEqual(rc, 0, text)
        rel = [c for c in r.calls if c[1:3] == ["release", "create"]]
        self.assertEqual(len(rel), 1)
        self.assertIn("a.zip", rel[0])


class ReplaceTests(Base):
    """Copy-only cleaning with .publicreplace and allow: lines. Fakes only."""
    def setUp(self):
        super().setUp()
        self.write("LICENSE", "Copyright Zed Fakeperson\n")
        self.write("app.py", "print('hi')  # Zed Fakeperson\n")
        self.write("docs/a.md", "phone 98765 43210\nZed Fakeperson\n")
        self.write("bin.dat", "Zed Fakeperson\0\1\2")
        self.write(".publiccheck", "# words\nZed Fakeperson\nre:(?<![\\d])98765 43210\n"
                   "re:[\\w.+-]+" + AT + "[\\w-]+(\\.[\\w-]+)+\nallow:someone" + AT + "example.com\n")
        self.commit()

    def copy_of(self, argv):
        """Run a dry run and also return {rel: bytes} of the copy as the scan sees it."""
        seen = {}
        orig = pp.scan_words

        def spy(root, checks, allow=()):
            for dp, _d, fs in os.walk(root):
                for n in fs:
                    full = os.path.join(dp, n)
                    with open(full, "rb") as f:
                        seen[os.path.relpath(full, root).replace(os.sep, "/")] = norm(f.read())
            return orig(root, checks, allow)
        pp.scan_words = spy
        try:
            rc, text, _ = self.go(argv)
        finally:
            pp.scan_words = orig
        return rc, text, seen

    def private(self, name):
        with open(os.path.join(self.dir, name), "rb") as f:
            return f.read()

    def test_without_rules_the_name_blocks(self):
        rc, text, _ = self.go([])
        self.assertEqual(rc, 1)
        self.assertIn("LICENSE:1", text)

    def test_replace_changes_copy_never_source(self):
        self.write(".publicreplace", "# rules\nZed Fakeperson => Project contributors\n"
                   "98765 43210 => 00000 00000\n")
        self.commit()
        before = {n: norm(self.private(n)) for n in ("LICENSE", "app.py", "docs/a.md", "bin.dat")}
        rc, text, seen = self.copy_of([])
        self.assertEqual(rc, 0, text)
        self.assertEqual(seen["LICENSE"], b"Copyright Project contributors\n")
        self.assertIn(b"Project contributors", seen["app.py"])
        self.assertEqual(seen["bin.dat"], before["bin.dat"])
        for n, data in before.items():
            self.assertEqual(norm(self.private(n)), data)
        self.assertIn("Replacements in the public copy only (4)", text)
        self.assertIn("LICENSE: 1 x", text)
        st = subprocess.run(["git", "status", "--porcelain"], cwd=self.dir,
                            capture_output=True, text=True).stdout
        self.assertEqual(st, "")

    def test_path_limited_rule(self):
        self.write(".publicreplace", "[LICENSE] Zed Fakeperson => Project contributors\n")
        self.commit()
        rc, text, seen = self.copy_of([])
        self.assertEqual(rc, 1)
        self.assertEqual(seen["LICENSE"], b"Copyright Project contributors\n")
        self.assertIn(b"Zed Fakeperson", seen["app.py"])
        self.assertIn("app.py:1", text)
        self.assertNotIn("LICENSE:1", text)

    def test_path_glob_with_folder(self):
        self.write(".publicreplace", "[docs/*.md] re:\\d{5} \\d{5} => 00000 00000\n"
                   "Zed Fakeperson => Project contributors\n")
        self.commit()
        rc, text, seen = self.copy_of([])
        self.assertEqual(rc, 0, text)
        self.assertIn(b"00000 00000", seen["docs/a.md"])

    def test_regex_rule(self):
        self.write(".publicreplace", "re:Zed\\s+Fake\\w+ => Project contributors\n")
        self.commit()
        rc, text, seen = self.copy_of([])
        self.assertEqual(seen["LICENSE"], b"Copyright Project contributors\n")
        self.assertEqual(rc, 1)
        self.assertIn("docs/a.md:1 matches", text)

    def test_allow_suppresses_only_exact_string(self):
        self.write(".publicreplace", "Zed Fakeperson => Project contributors\n"
                   "98765 43210 => 00000 00000\n")
        self.write("ok.txt", "mail someone" + AT + "example.com\n")
        self.commit()
        rc, text, _ = self.go([])
        self.assertEqual(rc, 0, text)
        self.write("ok.txt", "mail someone" + AT + "example.com and other" + AT + "example.com\n")
        self.commit()
        rc, text, _ = self.go([])
        self.assertEqual(rc, 1)
        self.assertIn("ok.txt:1", text)

    def test_publicreplace_never_reaches_copy(self):
        self.write(".publicreplace", "Zed Fakeperson => Project contributors\n"
                   "98765 43210 => 00000 00000\n")
        self.commit()
        rc, text, seen = self.copy_of([])
        self.assertEqual(rc, 0, text)
        self.assertNotIn(".publicreplace", seen)
        self.assertIn(".publicreplace", text.split("Files left out")[1])
        self.assertNotIn(".publicreplace", text.split("Files left out")[0])

    def test_publicreplace_left_out_even_if_not_in_publicignore(self):
        self.write(".publicignore", "PROGRESS.md\n")
        self.write(".publicreplace", "Zed Fakeperson => Project contributors\n")
        self.commit()
        files, left = pp.plan(pp.default_run, self.dir)
        self.assertIn(".publicreplace", left)
        self.assertNotIn(".publicreplace", files)

    @NEEDS_GITLEAKS
    def test_remaining_finding_still_blocks(self):
        self.write(".publicreplace", "Zed Fakeperson => Project contributors\n")
        self.write("extra.txt", "token = %s\n" % FAKE_KEY)
        self.commit()
        rc, text, _ = self.go([])
        self.assertEqual(rc, 1)
        self.assertIn("gitleaks", text)
        self.assertIn("docs/a.md:1", text)

    def test_bad_rule_line_stops(self):
        self.write(".publicreplace", "no arrow here\n")
        self.commit()
        rc, text, _ = self.go([])
        self.assertEqual(rc, 2)
        self.assertIn("publicreplace", text)


if __name__ == "__main__":
    unittest.main()
