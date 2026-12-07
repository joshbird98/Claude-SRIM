"""Updates: git clones, GitHub releases, wheel folders, the Windows launcher shuffle and the CLI."""

import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from strata import updates as U

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


@pytest.fixture(autouse=True)
def private_config(tmp_path, monkeypatch):
    """Keep settings and state out of the real config folder."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for k in ("STRATA_UPDATE_SOURCE", "STRATA_UPDATE_FOLDER", "STRATA_GITHUB_TOKEN", "STRATA_NO_UPDATE_CHECK", "CI"):
        monkeypatch.delenv(k, raising=False)


def test_versions_and_changelog():
    assert U.vkey("0.10.0") > U.vkey("0.9.9") > U.vkey("0.9") and U.vkey("v1.2.3") == (1, 2, 3)
    log = "# Changelog\n\n## 0.4.0 - 2027-01-01\n- four\n\n## 0.3.0\n- three\n\n## 0.2.0\n- two\n"
    assert U.changelog_since(log, "0.2.0").splitlines()[0] == "## 0.4.0 - 2027-01-01"
    assert "three" in U.changelog_since(log, "0.2.0") and "two" not in U.changelog_since(log, "0.2.0")
    assert U.changelog_since(log, "0.4.0") == ""


def test_settings_snooze_and_auto_check(monkeypatch):
    assert U.auto_check_enabled() and U.check_due()
    U.save_settings(auto_check=False, token="abc")
    assert not U.auto_check_enabled() and U.github_token() == "abc"
    U.save_settings(auto_check=None, token=None)
    assert U.auto_check_enabled() and U.github_token() is None
    U._save_state(last_check=__import__("time").time())
    assert not U.check_due(24)
    U.snooze("0.9.0", 1)
    assert U.snoozed("0.9.0") and not U.snoozed("0.9.1")
    assert U.wants_auto_check("run", ["run", "a.toml"], True) is False  # checked just now
    U._save_state(last_check=0)
    assert U.wants_auto_check("run", ["run", "a.toml"], True)
    assert not U.wants_auto_check("run", ["run", "a.toml", "--json"], True)
    assert not U.wants_auto_check("run", ["run", "a.toml"], False)
    assert not U.wants_auto_check("update", ["update"], True)
    monkeypatch.setenv("CI", "true")
    assert not U.wants_auto_check("run", ["run", "a.toml"], True)


# ----------------------------------------------------------------------------- git
def _git(cwd, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


def _write_version(repo, v, extra=None):
    (repo / "src" / "strata").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "strata" / "__init__.py").write_text(f'__version__ = "{v}"\n')
    (repo / "pyproject.toml").write_text('[project]\nname = "strata-ions"\n')
    for name, text in (extra or {}).items():
        (repo / name).write_text(text)


@pytest.fixture
def clones(tmp_path):
    """A GitHub stand-in (bare), a developer's clone that pushes, and the user's clone that updates."""
    remote, dev, user = tmp_path / "remote.git", tmp_path / "dev", tmp_path / "user"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    _git(tmp_path, "clone", "-q", str(remote), str(dev))
    _git(dev, "checkout", "-q", "-b", "main")
    _write_version(dev, "0.2.0", {"CHANGELOG.md": "# Changelog\n\n## 0.2.0\n- two\n"})
    _git(dev, "add", "-A")
    _git(dev, "commit", "-q", "-m", "first")
    _git(dev, "push", "-q", "origin", "main")
    _git(tmp_path, "clone", "-q", str(remote), str(user))
    return remote, dev, user


@needs_git
def test_git_source(clones, monkeypatch):
    remote, dev, user = clones
    monkeypatch.setattr(U, "__version__", "0.2.0")
    src = U.GitSource(user)
    info = src.check()
    assert not info.error and not info.available and info.latest == "0.2.0"

    # a new release upstream: version, changelog and dependencies change
    _write_version(dev, "0.3.0", {"CHANGELOG.md": "# Changelog\n\n## 0.3.0\n- molecules\n\n## 0.2.0\n- two\n"})
    _git(dev, "commit", "-q", "-am", "Molecular ions")
    _git(dev, "push", "-q", "origin", "main")
    info = U.UpdateInfo("git", "")
    info = src.check()
    assert info.available and info.latest == "0.3.0" and info.commits == 1 and not info.blocked
    assert "molecules" in info.notes and "Molecular ions" in info.notes and "two" not in info.notes
    assert info.headline() == "STRATA 0.3.0 is available (you have 0.2.0)."
    calls = []
    monkeypatch.setattr(U, "pip_install", lambda args, log=None: calls.append(args))
    assert src.apply(info) == "0.3.0"
    assert (user / "src" / "strata" / "__init__.py").read_text().count("0.3.0") == 1
    assert calls and calls[0][0] == "-e" and calls[0][1].startswith(str(user))

    # a commit that changes neither version nor dependencies: no pip
    monkeypatch.setattr(U, "__version__", "0.3.0")
    (dev / "notes.txt").write_text("hello")
    _git(dev, "add", "-A")
    _git(dev, "commit", "-q", "-m", "A small fix")
    _git(dev, "push", "-q", "origin", "main")
    calls.clear()
    info = src.check()
    assert info.available and info.headline().startswith("1 new change to STRATA 0.3.0")
    src.apply(info)
    assert not calls and (user / "notes.txt").exists()

    # a local edit to a file the update also changes: blocked, with what to do
    (dev / "notes.txt").write_text("upstream")
    _git(dev, "commit", "-q", "-am", "edit notes")
    _git(dev, "push", "-q", "origin", "main")
    (user / "notes.txt").write_text("mine")
    info = src.check()
    assert info.available and "notes.txt" in info.blocked and "git stash" in info.blocked
    with pytest.raises(U.UpdateError):
        U.install(info, source=src)


@needs_git
def test_git_source_without_upstream(clones):
    remote, dev, user = clones
    _git(user, "branch", "--unset-upstream")
    _git(user, "config", "--unset-all", "remote.origin.fetch")  # like a clone made by hand
    info = U.GitSource(user).check()
    assert not info.error and "origin/main" in info.where


# ----------------------------------------------------------------------------- GitHub releases
class _FakeGitHub(http.server.BaseHTTPRequestHandler):
    release = {}
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        self.seen.append((self.path, self.headers.get("Authorization")))
        if self.path.endswith("/releases/latest"):
            if self.headers.get("Authorization") != "Bearer good":
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(self.release).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif self.path.endswith("/assets/1"):  # GitHub sends the file from a signed URL elsewhere
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/signed/wheel")
            self.end_headers()
        elif self.path == "/signed/wheel":
            if self.headers.get("Authorization"):
                self.send_response(400)  # S3 refuses a second credential
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"PK fake wheel")


@pytest.fixture
def github(monkeypatch):
    srv = http.server.HTTPServer(("127.0.0.1", 0), _FakeGitHub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setenv("STRATA_GITHUB_API", base)
    _FakeGitHub.seen = []
    _FakeGitHub.release = {"tag_name": "v9.0.0", "body": "## 9.0.0\n- everything", "html_url": "page",
                           "assets": [{"name": "strata_ions-9.0.0-py3-none-any.whl", "url": f"{base}/assets/1"},
                                      {"name": "strata-ion-implant.skill", "url": f"{base}/assets/2"}]}
    yield base
    srv.shutdown()


def test_github_source(github, monkeypatch):
    info = U.GitHubSource("me/repo", None).check()
    assert info.error and "token" in info.error and not info.available
    info = U.GitHubSource("me/repo", "bad").check()
    assert info.error and not info.available
    src = U.GitHubSource("me/repo", "good")
    info = src.check()
    assert info.available and info.latest == "9.0.0" and info.notes.endswith("everything")
    assert info.detail["asset_name"].endswith(".whl")
    got = {}

    def fake_pip(args, log=None):
        got["args"] = args
        got["bytes"] = Path(args[-1].split("[")[0]).read_bytes()

    monkeypatch.setattr(U, "pip_install", fake_pip)
    assert src.apply(info) == "9.0.0"
    assert got["args"][0] == "--upgrade" and got["bytes"] == b"PK fake wheel"
    # the token went to GitHub's API only, never to the signed download URL
    assert ("/signed/wheel", None) in _FakeGitHub.seen
    _FakeGitHub.release["tag_name"] = "v0.0.1"
    assert not src.check().available


# ----------------------------------------------------------------------------- a folder of wheels
def test_folder_source(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "__version__", "0.3.0")
    d = tmp_path / "wheels"
    assert U.FolderSource(d).check().error
    d.mkdir()
    for v in ("0.2.0", "0.3.0", "0.10.0", "0.9.1"):
        (d / f"strata_ions-{v}-py3-none-any.whl").write_bytes(b"")
    (d / "CHANGELOG.md").write_text("## 0.10.0\n- ten\n## 0.9.1\n- nine\n## 0.3.0\n- three\n")
    info = U.FolderSource(d).check()
    assert info.available and info.latest == "0.10.0" and info.detail["wheel"].endswith("0.10.0-py3-none-any.whl")
    assert "nine" in info.notes and "three" not in info.notes
    monkeypatch.setenv("STRATA_UPDATE_SOURCE", "folder")
    monkeypatch.setenv("STRATA_UPDATE_FOLDER", str(d))
    assert isinstance(U.detect_source(), U.FolderSource)


def test_detect_source(monkeypatch, tmp_path):
    monkeypatch.setattr(U, "source_root", lambda: None)
    assert isinstance(U.detect_source(), U.GitHubSource)
    U.save_settings(folder=str(tmp_path))
    assert isinstance(U.detect_source(), U.FolderSource)
    U.save_settings(source="none")
    assert U.detect_source() is None


# ----------------------------------------------------------------------------- Windows launchers
def test_launchers_moved_aside_and_cleaned(tmp_path):
    d = tmp_path / "Scripts"
    d.mkdir()
    (d / "strata.exe").write_text("old cli")
    (d / "strata-gui.exe").write_text("old gui")
    moved, stuck = U._move_launchers_aside([d])
    assert len(moved) == 2 and not stuck and not (d / "strata.exe").exists()
    (d / "strata.exe").write_text("new cli")  # pip wrote a new one; it did not write strata-gui.exe
    U._settle_launchers(moved)
    assert (d / "strata.exe").read_text() == "new cli" and (d / "strata-gui.exe").read_text() == "old gui"
    assert not list(d.glob("*.old-*"))
    (d / "strata.exe.old-1-2").write_text("left behind by a running copy")
    U.cleanup_old_launchers([d])
    assert not list(d.glob("*.old-*")) and (d / "strata.exe").exists()


def test_installed_extras():
    ex = U.installed_extras()
    assert isinstance(ex, list) and "dev" in ex  # the test environment has the dev extra


# ----------------------------------------------------------------------------- the command line
class _FakeSource:
    kind = "fake"

    def __init__(self, available=True, blocked=None):
        self.available, self.blocked, self.applied = available, blocked, 0

    def describe(self):
        return "a fake source"

    def check(self, interactive=False):
        i = U.UpdateInfo("fake", "a fake source", current="0.3.0", latest="0.4.0" if self.available else "0.3.0",
                         available=self.available, notes="## 0.4.0\n- better", key="0.4.0", blocked=self.blocked)
        return i

    def apply(self, info, log=None):
        self.applied += 1
        return "0.4.0"


def test_cli_update(monkeypatch):
    from click.testing import CliRunner

    from strata.cli import main

    fake = _FakeSource()
    monkeypatch.setattr(U, "detect_source", lambda: fake)
    r = CliRunner().invoke(main, ["update", "--check"])
    assert r.exit_code == 0 and "0.4.0 is available" in r.output and fake.applied == 0
    r = CliRunner().invoke(main, ["update", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["available"] and fake.applied == 0  # never installs unasked
    r = CliRunner().invoke(main, ["update", "--yes"])
    assert r.exit_code == 0 and fake.applied == 1 and "Updated to STRATA 0.4.0" in r.output
    r = CliRunner().invoke(main, ["update"], input="n\n")  # CliRunner input is not a terminal: no prompt, no install
    assert fake.applied == 1
    blocked = _FakeSource(blocked="local changes")
    monkeypatch.setattr(U, "detect_source", lambda: blocked)
    r = CliRunner().invoke(main, ["update", "--yes"])
    assert r.exit_code == 1 and "local changes" in r.output and blocked.applied == 0
    r = CliRunner().invoke(main, ["update", "--auto-check", "off"])
    assert r.exit_code == 0 and U.settings()["auto_check"] is False
    r = CliRunner().invoke(main, ["update", "--token", "secret", "--check"])
    assert "secret" not in r.output and U.settings()["token"] == "secret"


def test_cli_offers_update_after_a_command(monkeypatch):
    from strata import cli

    fake = _FakeSource()
    bg = U.BackgroundCheck(source=fake)
    bg.start()
    answers = iter([False, True])
    monkeypatch.setattr(cli.click, "confirm", lambda *a, **k: next(answers))
    cli._offer_update(bg)  # "n": snoozed, nothing installed
    assert fake.applied == 0 and U.snoozed("0.4.0")
    cli._offer_update(bg)  # snoozed: not asked again
    assert fake.applied == 0
    U._save_state(snooze={})
    cli._offer_update(bg)  # "y"
    assert fake.applied == 1


# ----------------------------------------------------------------------------- finishing after STRATA closes
def test_pip_install_defers_when_a_launcher_is_running(tmp_path, monkeypatch):
    d = tmp_path / "Scripts"
    d.mkdir()
    (d / "strata.exe").write_text("cli")
    (d / "strata-gui.exe").write_text("gui (running)")
    monkeypatch.setattr(U, "_WINDOWS", True)
    monkeypatch.setattr(U, "_script_dirs", lambda: [d])
    real_rename = Path.rename

    def rename(self, target):
        if self.name == "strata-gui.exe":
            raise PermissionError(32, "The process cannot access the file because it is being used by another process")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    ran = []
    monkeypatch.setattr(U, "_run", lambda *a, **k: ran.append(a))
    with pytest.raises(U.RestartNeeded) as e:
        U.pip_install(["--upgrade", "x.whl"])
    assert "strata-gui.exe" in e.value.reason and e.value.pip_args == ["--upgrade", "x.whl"]
    assert not ran and (d / "strata.exe").read_text() == "cli"  # pip never ran; the launcher it moved is back
    assert not list(d.glob("*.old-*"))


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _run_helper(cmd, pip_cmd):
    spec_file = Path(cmd[2])
    spec = json.loads(spec_file.read_text())
    spec["pip"] = pip_cmd
    spec_file.write_text(json.dumps(spec))
    subprocess.run([sys.executable, cmd[1], cmd[2]], check=True, timeout=120)
    return spec


def test_finish_after_exit(tmp_path, monkeypatch):
    spawned = []
    monkeypatch.setattr(U, "spawn_detached", lambda cmd: spawned.append(cmd))
    wheel = tmp_path / "strata_ions-9.9.9-py3-none-any.whl"
    wheel.write_bytes(b"")
    marker = tmp_path / "restarted.txt"
    pending = U.RestartNeeded(["--upgrade", str(wheel)], "strata.exe is running", version="9.9.9", cleanup=[str(wheel)])
    log = U.finish_after_exit(pending, restart_cmd=[sys.executable, "-c", f"open({str(marker)!r}, 'w').write('ok')"],
                              wait_pids=[_dead_pid()])
    assert spawned and Path(spawned[0][1]).name == "finish_update.py"
    assert U._state()["deferred"]["pending"] and U.take_deferred_result() is None  # still running
    spec = _run_helper(spawned[0], [sys.executable, "-c", "print('installed')"])
    assert spec["pip"][-1] == "print('installed')"
    assert "Installed STRATA 9.9.9" in log.read_text()
    assert not wheel.exists() and not Path(spawned[0][1]).parent.exists()  # cleaned up, the helper too
    for _ in range(100):
        if marker.exists():
            break
        __import__("time").sleep(0.05)
    assert marker.read_text() == "ok"  # STRATA started again
    assert U._state()["installed"] == "9.9.9"
    done = U.take_deferred_result()
    assert done["ok"] and done["version"] == "9.9.9" and U.take_deferred_result() is None

    # pip fails: reported, and nothing is restarted twice
    spawned.clear()
    U.finish_after_exit(U.RestartNeeded(["x"], "busy", version="9.9.10"), wait_pids=[_dead_pid()])
    _run_helper(spawned[0], [sys.executable, "-c", "import sys; sys.exit('ERROR: no such wheel')"])
    done = U.take_deferred_result()
    assert done and not done["ok"] and "did not finish" in log.read_text() and "no such wheel" in log.read_text()


def test_cli_defers_on_windows(monkeypatch):
    from click.testing import CliRunner

    from strata.cli import main

    class Busy(_FakeSource):
        def apply(self, info, log=None):
            raise U.RestartNeeded(["--upgrade", "w.whl"], "strata.exe is running, and Windows cannot replace a "
                                  "running program", version="0.4.0")

    monkeypatch.setattr(U, "detect_source", lambda: Busy())
    handed = []
    monkeypatch.setattr(U, "finish_after_exit", lambda r, *a, **k: handed.append(r) or Path("update.log"))
    r = CliRunner().invoke(main, ["update", "--yes"])
    assert r.exit_code == 0 and handed and "as soon as this command ends" in r.output


def test_preload_modules():
    import strata

    U.preload_modules()  # must not start anything (no strata.gui.__main__ / strata.__main__)
    assert "strata.molecule" in sys.modules and "strata.output.molecular" in sys.modules
    assert strata.__version__
