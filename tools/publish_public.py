#!/usr/bin/env python3
"""Publish a clean public copy of this private repo.

Usage (run from anywhere inside the private repo):
  python tools/publish_public.py                      dry run: show what would go public
  python tools/publish_public.py --publish            publish (you must type the repo name)
  python tools/publish_public.py --public-name NAME   public repo name (default <repo>-public)
  python tools/publish_public.py --release v1.0.0 [files...]   make a release on the public repo

What it does:
  1. Refuses to run if the working tree has uncommitted changes.
  2. Takes `git ls-files`, removes everything matched by .publicignore.
  3. Applies the private .publicreplace rules to the COPY only (text files),
     so personal details become neutral stand-ins. The private repo is never written.
     Rule lines: `old => new`, `re:pattern => new`, optional `[path/glob]` first.
  4. Scans the clean copy with gitleaks and with the words in .publiccheck
     (`allow:text` lines in .publiccheck skip exact known fake strings).
  5. Any finding blocks publishing.
  6. Publishing makes a fresh single-commit repo (no old history) or updates
     an existing public repo with one new commit. Never force pushes.
It never changes, renames or pushes the private repo.
"""
import argparse
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import tempfile

GITLEAKS_FALLBACK = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
    "Gitleaks.Gitleaks_Microsoft.Winget.Source_8wekyb3d8bbwe", "gitleaks.exe")
# Private control files: never public, whatever .publicignore says.
ALWAYS_OUT = {".publiccheck", ".publicignore", ".publicreplace"}
BOT = ["-c", "user.name=Public release", "-c", "user.email=noreply@users.noreply.github.com"]


def find_gitleaks():
    """Path to gitleaks: on PATH, or the usual winget install folder on Windows. None if missing."""
    exe = shutil.which("gitleaks")
    if exe:
        return exe
    return GITLEAKS_FALLBACK if os.path.isfile(GITLEAKS_FALLBACK) else None


def default_run(cmd, cwd=None, timeout=300):
    """Run a command. Returns (returncode, combined output)."""
    if cmd and cmd[0] == "gitleaks":
        exe = find_gitleaks()
        if not exe:
            return 127, ("gitleaks is not installed. Install it (https://github.com/gitleaks/gitleaks) "
                         "and make sure it is on PATH, then run this again.")
        cmd = [exe] + list(cmd[1:])
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


class Fail(Exception):
    pass


def git(run, repo, *args):
    rc, out = run(["git", *args], cwd=repo)
    if rc != 0:
        raise Fail("git %s failed: %s" % (" ".join(args[:2]), out.strip()[:300]))
    return out


def load_checks(path):
    """Read .publiccheck: '#' comments, 're:' prefix = regex, else a plain word."""
    checks = []
    if not os.path.isfile(path):
        return checks
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("allow:"):
                continue
            if line.startswith("re:"):
                checks.append((line, re.compile(line[3:])))
            else:
                checks.append((line, re.compile(re.escape(line), re.I)))
    return checks


def load_allow(path):
    """Read the 'allow:' lines of .publiccheck: exact strings that are known fakes."""
    allow = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if line.startswith("allow:") and line[6:].strip():
                    allow.append(line[6:].strip())
    return allow


def load_rules(path):
    """Read .publicreplace. Returns a list of (label, glob or None, regex, new)."""
    rules = []
    if not os.path.isfile(path):
        return rules
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            glob = None
            m = re.match(r"\[([^\]]+)\]\s*(.*)$", line)
            if m:
                glob, line = m.group(1).strip(), m.group(2)
            if " => " not in line:
                raise Fail(".publicreplace line %d has no ' => ': %s" % (n, line[:60]))
            old, new = line.split(" => ", 1)
            old, new = old.strip(), new.strip()
            if old.startswith("re:"):
                try:
                    rx = re.compile(old[3:])
                except re.error as e:
                    raise Fail(".publicreplace line %d bad regex: %s" % (n, e))
            else:
                rx = re.compile(re.escape(old))
            if not old.removeprefix("re:"):
                raise Fail(".publicreplace line %d has an empty pattern" % n)
            label = "%s%s => %s" % ("[%s] " % glob if glob else "", old, new)
            rules.append((label, glob, rx, new))
    return rules


def apply_rules(root, rules):
    """Apply rules to text files under root (the copy). Returns [(label, rel, count)]."""
    stats = []
    if not rules:
        return stats
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            with open(full, "rb") as f:
                data = f.read()
            if b"\0" in data[:8000]:
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            changed = False
            for label, glob, rx, new in rules:
                if glob and not (fnmatch.fnmatchcase(rel, glob) or
                                 ("/" not in glob and fnmatch.fnmatchcase(name, glob))):
                    continue
                text, n = rx.subn(lambda _m, new=new: new, text)
                if n:
                    stats.append((label, rel, n))
                    changed = True
            if changed:
                with open(full, "wb") as f:
                    f.write(text.encode("utf-8"))
    return stats


def scan_words(root, checks, allow=()):
    findings = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                with open(full, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            if b"\0" in data[:8000]:
                continue
            text = data.decode("utf-8", "replace")
            for n, line in enumerate(text.splitlines(), 1):
                for a in allow:
                    line = line.replace(a, "")
                for label, rx in checks:
                    if rx.search(line):
                        findings.append("%s:%d matches %s" % (rel, n, label))
    return findings


def plan(run, repo):
    """Return (public_files, left_out) as sorted lists of repo-relative paths."""
    allf = [p for p in git(run, repo, "ls-files").splitlines() if p]
    ign = os.path.join(repo, ".publicignore")
    out = set()
    if os.path.isfile(ign):
        rc, txt = run(["git", "ls-files", "-ci", "--exclude-from=.publicignore"], cwd=repo)
        if rc != 0:
            raise Fail("git could not read .publicignore: " + txt.strip()[:200])
        out = {p for p in txt.splitlines() if p}
    out |= {p for p in allf if p in ALWAYS_OUT}
    return sorted(p for p in allf if p not in out), sorted(out)


def build_copy(repo, files, dest):
    for rel in files:
        src = os.path.join(repo, rel)
        if not os.path.isfile(src):
            continue
        dst = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)


def owner_of(run, repo):
    rc, url = run(["git", "remote", "get-url", "origin"], cwd=repo)
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?\s*$", url or "")
    if not m:
        raise Fail("cannot read the GitHub owner from the origin remote")
    return m.group(1), m.group(2)


def clear_dir(path):
    for name in os.listdir(path):
        if name == ".git":
            continue
        full = os.path.join(path, name)
        if os.path.isdir(full):
            shutil.rmtree(full, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
        else:
            os.remove(full)


def publish(run, copy_dir, owner, public, sha, tmp):
    full = "%s/%s" % (owner, public)
    rc, _ = run(["gh", "repo", "view", full])
    if rc != 0:
        msg = "Public release from %s" % sha
        git(run, copy_dir, "init", "-b", "main")
        git(run, copy_dir, "add", "-A")
        git(run, copy_dir, *BOT, "commit", "-m", msg)
        rc, out = run(["gh", "repo", "create", full, "--public", "--source", ".",
                       "--remote", "origin", "--push"], cwd=copy_dir)
        if rc != 0:
            raise Fail("gh repo create failed: " + out.strip()[:300])
        return "created %s with one commit" % full
    clone = os.path.join(tmp, "clone")
    rc, out = run(["gh", "repo", "clone", full, clone])
    if rc != 0:
        raise Fail("gh repo clone failed: " + out.strip()[:300])
    clear_dir(clone)
    for name in os.listdir(copy_dir):
        if name == ".git":
            continue
        s, d = os.path.join(copy_dir, name), os.path.join(clone, name)
        shutil.copytree(s, d) if os.path.isdir(s) else shutil.copy2(s, d)
    git(run, clone, "add", "-A")
    if not git(run, clone, "status", "--porcelain").strip():
        return "%s already matches, nothing to push" % full
    git(run, clone, *BOT, "commit", "-m", "Update from %s" % sha)
    rc, out = run(["git", "push", "origin", "HEAD"], cwd=clone)
    if rc != 0:
        raise Fail("push failed: " + out.strip()[:300])
    return "updated %s with one new commit" % full


def main(argv=None, run=default_run, input_fn=input, out=print):
    ap = argparse.ArgumentParser(description="Clean public publish tool")
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--public-name")
    ap.add_argument("--release", metavar="vX.Y.Z")
    ap.add_argument("--repo", default=".", help="path inside the private repo")
    ap.add_argument("files", nargs="*", help="release files (with --release)")
    a = ap.parse_args(argv)
    try:
        return _main(a, run, input_fn, out)
    except Fail as e:
        out("STOP: %s" % e)
        return 2


def _main(a, run, input_fn, out):
    repo = git(run, os.path.abspath(a.repo), "rev-parse", "--show-toplevel").strip()
    if git(run, repo, "status", "--porcelain").strip():
        raise Fail("uncommitted changes in the private repo. Commit or stash first.")
    owner, name = owner_of(run, repo)
    public = a.public_name or name + "-public"
    sha = git(run, repo, "rev-parse", "--short", "HEAD").strip()
    files, left = plan(run, repo)
    tmp = tempfile.mkdtemp(prefix="publish_public_")
    try:
        copy_dir = os.path.join(tmp, "copy")
        os.makedirs(copy_dir)
        build_copy(repo, files, copy_dir)
        stats = apply_rules(copy_dir, load_rules(os.path.join(repo, ".publicreplace")))
        findings = []
        gl_args = ["gitleaks", "dir", ".", "--redact", "--no-banner"]
        gi = os.path.join(repo, ".gitleaksignore")
        if os.path.isfile(gi):
            gl_args += ["--gitleaks-ignore-path", gi]
        rc, glout = run(gl_args, cwd=copy_dir)
        if rc == 1:
            findings.append("gitleaks found secrets:\n" + glout.strip()[-1500:])
        elif rc != 0:
            findings.append("gitleaks could not run (exit %s): %s" % (rc, glout.strip()[:200]))
        pc = os.path.join(repo, ".publiccheck")
        findings += scan_words(copy_dir, load_checks(pc), load_allow(pc))

        out("Private repo: %s/%s at %s" % (owner, name, sha))
        out("Public repo would be: %s/%s" % (owner, public))
        out("\nFiles going public (%d):" % len(files))
        for f in files:
            out("  " + f)
        out("\nFiles left out (%d):" % len(left))
        for f in left:
            out("  " + f)
        out("\nReplacements in the public copy only (%d):" % sum(c for _, _, c in stats))
        per_rule = {}
        for label, rel, c in stats:
            per_rule[label] = per_rule.get(label, 0) + c
        for label, c in per_rule.items():
            out("  %d x %s" % (c, label))
        for label, rel, c in stats:
            out("    %s: %d x %s" % (rel, c, label))
        out("\nFindings (%d):" % len(findings))
        for f in findings:
            out("  " + f)
        if findings:
            out("\nBLOCKED: fix the findings first.")
            return 1
        if not (a.publish or a.release):
            out("\nDry run only. Nothing was published.")
            return 0
        typed = input_fn("\nType the private repo name (%s) to confirm: " % name).strip()
        if typed != name:
            out("Confirmation did not match. Nothing was published.")
            return 3
        if a.publish:
            out(publish(run, copy_dir, owner, public, sha, tmp))
        if a.release:
            cmd = ["gh", "release", "create", a.release, *a.files, "--repo",
                   "%s/%s" % (owner, public), "--title", a.release, "--generate-notes"]
            rc, o = run(cmd)
            if rc != 0:
                raise Fail("gh release failed: " + o.strip()[:300])
            out("release %s created on %s/%s" % (a.release, owner, public))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
