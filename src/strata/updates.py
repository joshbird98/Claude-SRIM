"""Updates: find out whether a newer STRATA exists, and install it.

Where updates come from is worked out from how STRATA was installed:

- **git**: an editable install of a git clone (``pip install -e .``). The clone fetches its
  branch from GitHub with your usual git login and fast-forwards to it; ``pip`` runs again
  only when the version or the dependencies changed.
- **github**: the latest release of the GitHub repository. While the repository is private
  this needs a read-only access token (``strata update --token ...`` or the
  ``STRATA_GITHUB_TOKEN`` environment variable).
- **folder**: a folder where new ``strata_ions-*.whl`` files are put, for example a shared
  or synced drive (``strata update --folder ...``).

``strata update`` checks and asks [Y/n]; the desktop app shows a bar with an *Update now*
button. Interactive commands also check in the background at most once a day; set
``STRATA_NO_UPDATE_CHECK=1`` or run ``strata update --auto-check off`` to stop that.

On Windows, ``pip`` cannot overwrite ``strata.exe`` or ``strata-gui.exe`` while they run, but a
running program can be renamed: the launchers are moved aside before ``pip`` runs and the
leftovers are deleted the next time STRATA starts.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Optional

from . import __version__

REPO = "joshbird98/Claude-SRIM"
DIST = "strata-ions"
_LAUNCHERS = ("strata.exe", "strata-gui.exe")
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: no console flashing up from the app


class UpdateError(RuntimeError):
    pass


def vkey(v: str) -> tuple:
    """'0.10.2' -> (0, 10, 2); good enough for STRATA's plain version numbers."""
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


@dataclass
class UpdateInfo:
    source: str                     # git | github | folder
    where: str                      # what was checked, for people
    current: str = field(default_factory=lambda: __version__)  # the running version
    latest: Optional[str] = None    # newest version found
    available: bool = False
    notes: str = ""                 # what's new (markdown)
    commits: int = 0                # git: commits not yet in this clone
    key: str = ""                   # identifies the update (a version, or a git commit)
    blocked: Optional[str] = None   # an update exists but cannot be installed automatically: why
    error: Optional[str] = None     # the check itself failed: why
    detail: dict = field(default_factory=dict)

    def headline(self) -> str:
        if self.error:
            return f"Could not check for updates: {self.error}"
        if not self.available:
            return f"STRATA {self.current} is up to date."
        if self.latest and vkey(self.latest) > vkey(self.current):
            return f"STRATA {self.latest} is available (you have {self.current})."
        n = self.commits
        return f"{n} new change{'s' if n != 1 else ''} to STRATA {self.current} {'are' if n != 1 else 'is'} available."

    def to_dict(self) -> dict:
        d = asdict(self)
        d["headline"] = self.headline()
        return d


# ----------------------------------------------------------------------------- settings
def _config() -> dict:
    from .library import _read_config

    return _read_config()


def settings() -> dict:
    return dict(_config().get("updates") or {})


def save_settings(**values) -> None:
    """Merge values into the 'updates' section of STRATA's config file (None removes a key)."""
    from .library import _read_config, config_path

    cfg = _read_config()
    up = dict(cfg.get("updates") or {})
    for k, v in values.items():
        if v is None:
            up.pop(k, None)
        else:
            up[k] = v
    cfg["updates"] = up
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _state_path() -> Path:
    from .library import config_path

    return config_path().with_name("update_state.json")


def _state() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(**values) -> None:
    s = _state()
    s.update(values)
    try:
        p = _state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(s, indent=2), encoding="utf-8")
    except OSError:
        pass


def auto_check_enabled() -> bool:
    """Background checks: off under CI, with STRATA_NO_UPDATE_CHECK, or when turned off."""
    if os.environ.get("STRATA_NO_UPDATE_CHECK") or os.environ.get("CI"):
        return False
    return bool(settings().get("auto_check", True))


def check_due(hours: float = 24.0) -> bool:
    return time.time() - float(_state().get("last_check", 0)) >= hours * 3600


def snoozed(key: str) -> bool:
    return float((_state().get("snooze") or {}).get(key, 0)) > time.time()


def snooze(key: str, days: float = 7.0) -> None:
    s = {k: v for k, v in (_state().get("snooze") or {}).items() if float(v) > time.time()}
    s[key] = time.time() + days * 86400
    _save_state(snooze=s)


# ----------------------------------------------------------------------------- where updates come from
def source_root() -> Optional[Path]:
    """The git clone this STRATA runs from, if it is an editable install of one."""
    root = Path(__file__).resolve().parents[2]
    if (root / ".git").exists() and (root / "pyproject.toml").exists() and (root / "src" / "strata").is_dir():
        return root
    return None


def github_token() -> Optional[str]:
    return os.environ.get("STRATA_GITHUB_TOKEN") or settings().get("token") or None


def detect_source():
    """The source to update from (see the module docstring), or None for a plain copy of the code."""
    pref = (os.environ.get("STRATA_UPDATE_SOURCE") or settings().get("source") or "auto").lower()
    folder = os.environ.get("STRATA_UPDATE_FOLDER") or settings().get("folder")
    root = source_root()
    if pref == "none":
        return None
    if pref == "git" or (pref == "auto" and root is not None):
        if root is None:
            return None
        return GitSource(root)
    if pref == "folder" or (pref == "auto" and folder):
        return FolderSource(folder) if folder else None
    return GitHubSource(settings().get("repo") or REPO, github_token())


def describe_setup() -> str:
    src = detect_source()
    where = src.describe() if src else "none (not a git clone; set a folder or a GitHub token with strata update)"
    return f"{where}; automatic checks {'on' if auto_check_enabled() else 'off'}"


# ----------------------------------------------------------------------------- running programs
def _run(cmd, *, env=None, timeout=120, cwd=None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                          timeout=timeout, cwd=cwd, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)


def _tail(text: str, n: int = 12) -> str:
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def _python() -> str:
    """The interpreter to run pip with: python.exe rather than pythonw.exe when both exist."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def installed_extras() -> list:
    """Extras of strata-ions whose packages are all installed ('gui', 'excel' ...), to keep them on update."""
    from importlib import metadata

    try:
        reqs = metadata.distribution(DIST).requires or []
    except metadata.PackageNotFoundError:
        return []
    extras: dict = {}
    for r in reqs:
        m = re.search(r"extra\s*==\s*['\"]([^'\"]+)['\"]", r)
        n = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", r)
        if m and n:
            extras.setdefault(m.group(1), []).append(n.group(1))

    def have(name):
        try:
            metadata.version(name)
            return True
        except metadata.PackageNotFoundError:
            return False

    return sorted(e for e, names in extras.items() if all(have(n) for n in names))


def _extras_suffix() -> str:
    ex = installed_extras()
    return f"[{','.join(ex)}]" if ex else ""


def _script_dirs() -> list:
    import sysconfig

    dirs = []
    for get in (lambda: sysconfig.get_path("scripts"), lambda: sysconfig.get_path("scripts", f"{os.name}_user"),
                lambda: str(Path(shutil.which("strata")).parent) if shutil.which("strata") else None):
        try:
            d = get()
        except Exception:
            d = None
        if d and Path(d).is_dir() and Path(d).resolve() not in dirs:
            dirs.append(Path(d).resolve())
    return dirs


def _move_launchers_aside(dirs=None) -> list:
    """Rename strata.exe / strata-gui.exe so pip can write new ones even while they run (Windows)."""
    moved = []
    stamp = f"{os.getpid()}-{int(time.time())}"
    for d in dirs if dirs is not None else _script_dirs():
        for name in _LAUNCHERS:
            p = Path(d) / name
            if p.exists():
                q = p.with_name(f"{name}.old-{stamp}")
                try:
                    p.rename(q)
                    moved.append((p, q))
                except OSError:
                    pass
    return moved


def _settle_launchers(moved) -> None:
    """After pip: delete the old launchers it replaced, put back any it did not write."""
    for p, q in moved:
        if p.exists():
            try:
                q.unlink()
            except OSError:
                pass  # still running: removed by cleanup_old_launchers() next time
        else:
            try:
                q.rename(p)
            except OSError:
                pass


def cleanup_old_launchers(dirs=None) -> None:
    """Delete launchers left behind by an update while they were running."""
    if dirs is None and sys.platform != "win32":
        return
    try:
        for d in dirs if dirs is not None else _script_dirs():
            for f in Path(d).glob("strata*.exe.old-*"):
                try:
                    f.unlink()
                except OSError:
                    pass
    except Exception:
        pass


def pip_install(args, log: Callable = None) -> None:
    cmd = [_python(), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", *args]
    if log:
        log("Running: pip install " + " ".join(args))
    moved = _move_launchers_aside() if sys.platform == "win32" else []
    try:
        r = _run(cmd, timeout=1800)
    except Exception:
        _settle_launchers(moved)
        raise
    _settle_launchers(moved)
    if r.returncode != 0:
        raise UpdateError("pip could not install the update:\n" + _tail(r.stderr or r.stdout))


# ----------------------------------------------------------------------------- what's new
_HEAD = re.compile(r"^##\s+\[?v?(\d+(?:\.\d+)+)\]?.*$", re.M)


def changelog_since(text: str, current: str, limit: int = 6) -> str:
    """The CHANGELOG.md sections for versions newer than ``current``."""
    if not text:
        return ""
    heads = list(_HEAD.finditer(text))
    out = []
    for i, m in enumerate(heads):
        if vkey(m.group(1)) <= vkey(current):
            continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out.append(text[m.start():end].strip())
        if len(out) >= limit:
            break
    return "\n\n".join(out)


# ----------------------------------------------------------------------------- git clone
class GitSource:
    kind = "git"

    def __init__(self, root):
        self.root = Path(root)

    def describe(self) -> str:
        return f"git clone at {self.root}"

    def _git(self, *args, interactive=False, timeout=60, check=True, strip=True) -> str:
        git = shutil.which("git")
        if not git:
            raise UpdateError("git is not installed (or not on PATH)")
        env = dict(os.environ)
        if not interactive:  # a background check must never stop to ask for a password
            env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
            env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        try:
            r = _run([git, "-c", "core.quotepath=off", "-c", "i18n.logOutputEncoding=utf-8", "-C", str(self.root),
                      *args], env=env, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise UpdateError(f"git {args[0]} took too long (no network?)")
        if check and r.returncode != 0:
            raise UpdateError(_tail(r.stderr or r.stdout, 6) or f"git {args[0]} failed")
        return r.stdout.strip() if strip else r.stdout

    def _version_at(self, ref: str) -> Optional[str]:
        text = self._git("show", f"{ref}:src/strata/__init__.py", check=False)
        m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
        return m.group(1) if m else None

    def _upstream(self, interactive=False):
        """(ref, remote): the branch this clone follows, or origin/<branch> when none is set."""
        try:
            up = self._git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
            return up, up.split("/", 1)[0]
        except UpdateError:
            pass
        branch = self._git("rev-parse", "--abbrev-ref", "HEAD")
        if branch == "HEAD":
            raise UpdateError("this clone is not on a branch (detached HEAD); check out main first: git checkout main")
        remotes = self._git("remote").split()
        if "origin" not in remotes:
            raise UpdateError("this clone has no 'origin' remote to update from")
        return f"origin/{branch}", "origin"

    def check(self, interactive=False) -> UpdateInfo:
        info = UpdateInfo("git", self.describe())
        try:
            up, remote = self._upstream()
            info.where = f"git clone at {self.root} ({up})"
            branch = up.split("/", 1)[1]
            self._git("fetch", "--quiet", remote, f"+refs/heads/{branch}:refs/remotes/{up}",
                      interactive=interactive, timeout=90)
            if not self._git("rev-parse", "--verify", "--quiet", f"refs/remotes/{up}", check=False):
                raise UpdateError(f"there is no branch {up} on GitHub to update from")
            behind = int(self._git("rev-list", "--count", f"HEAD..{up}"))
            ahead = int(self._git("rev-list", "--count", f"{up}..HEAD"))
        except UpdateError as e:
            info.error = f"git could not check for updates: {e}"
            return info
        info.commits = behind
        info.latest = self._version_at(up) or __version__
        if behind == 0:
            return info
        info.available = True
        info.key = "git:" + self._git("rev-parse", up)
        info.detail = {"upstream": up, "ahead": ahead}
        subjects = self._git("log", "--no-merges", "--format=- %s", "-n", "15", f"HEAD..{up}")
        notes = changelog_since(self._git("show", f"{up}:CHANGELOG.md", check=False), info.current)
        info.notes = (notes + "\n\n" if notes else "") + f"Changes ({behind}):\n{subjects}"
        if ahead:
            info.blocked = (f"this clone has {ahead} commit(s) of its own that are not on {up}, so it cannot simply "
                            f"move forward. Merge by hand: cd \"{self.root}\" && git pull")
            return info
        status = self._git("status", "--porcelain", "--untracked-files=no", strip=False)  # "XY path" lines
        local = {ln[3:].strip().split(" -> ")[-1] for ln in status.splitlines() if len(ln) > 3}
        incoming = set(self._git("diff", "--name-only", "HEAD", up).splitlines())
        clash = sorted(local & incoming)
        if clash:
            info.blocked = ("you have changed files that the update also changes: " + ", ".join(clash[:6]) +
                            (" ..." if len(clash) > 6 else "") + f". Keep your changes with: cd \"{self.root}\" && "
                            "git stash && strata update && git stash pop")
        return info

    def apply(self, info: UpdateInfo, log: Callable = None) -> str:
        log = log or (lambda s: None)
        old = self._git("rev-parse", "HEAD")
        old_version = self._version_at("HEAD")
        up = info.detail["upstream"]
        log(f"Moving {self.root} forward to {up}...")
        self._git("merge", "--ff-only", "--quiet", up)
        new_version = self._version_at("HEAD") or info.latest or __version__
        changed = self._git("diff", "--name-only", old, "HEAD", "--", "pyproject.toml", "setup.py", "setup.cfg")
        if changed or new_version != old_version:
            log("The version or the dependencies changed: reinstalling.")
            try:
                pip_install(["-e", f"{self.root}{_extras_suffix()}"], log)
            except UpdateError as e:
                raise UpdateError(f"The code was updated to {new_version}, but reinstalling it failed. Run this in "
                                  f"a terminal to finish:\n  cd \"{self.root}\"\n  python -m pip install -e "
                                  f"\".{_extras_suffix()}\"\n\n{e}")
        return new_version


# ----------------------------------------------------------------------------- GitHub releases
class GitHubSource:
    kind = "github"

    def __init__(self, repo: str = REPO, token: Optional[str] = None):
        self.repo = repo
        self.token = token
        self.api = os.environ.get("STRATA_GITHUB_API", "https://api.github.com").rstrip("/")

    def describe(self) -> str:
        return f"GitHub releases of {self.repo}" + ("" if self.token else " (no access token)")

    def _request(self, url, accept="application/vnd.github+json", auth=True, timeout=20):
        import urllib.error
        import urllib.request

        headers = {"Accept": accept, "User-Agent": f"strata/{__version__}", "X-GitHub-Api-Version": "2022-11-28"}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None

        req = urllib.request.Request(url, headers=headers)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            return opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                # the asset itself lives on a signed URL that must not get the token
                nxt = urllib.request.Request(e.headers["Location"], headers={"User-Agent": headers["User-Agent"]})
                return urllib.request.urlopen(nxt, timeout=timeout)
            raise

    def check(self, interactive=False) -> UpdateInfo:
        import urllib.error

        info = UpdateInfo("github", self.describe())
        try:
            with self._request(f"{self.api}/repos/{self.repo}/releases/latest") as r:
                rel = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and self.token:
                info.error = "GitHub refused the access token (expired, or it cannot read this repository)"
            elif e.code == 404 and not self.token:
                info.error = (f"{self.repo} is private, so STRATA needs a read-only GitHub token to see its releases: "
                              "strata update --token YOUR_TOKEN (see the help page on updating)")
            elif e.code == 404:
                info.error = f"no releases of {self.repo} yet, or the token cannot read that repository"
            else:
                info.error = f"GitHub answered {e.code} {e.reason}"
            return info
        except Exception as e:  # no network, proxy, DNS ...
            info.error = f"could not reach GitHub ({e.__class__.__name__}: {e})"
            return info
        tag = str(rel.get("tag_name") or "")
        info.latest = tag.lstrip("vV") or None
        wheels = [a for a in rel.get("assets") or [] if re.match(r"strata_ions-.+\.whl$", a.get("name", ""))]
        info.notes = (rel.get("body") or "").split("<!-- install -->")[0].strip()  # "what's new", not how to install
        info.key = info.latest or ""
        info.detail = {"tag": tag, "page": rel.get("html_url")}
        if not info.latest or vkey(info.latest) <= vkey(info.current):
            return info
        info.available = True
        if not wheels:
            info.blocked = f"release {tag} has no wheel to install; download it from {rel.get('html_url')}"
        else:
            info.detail.update(asset=wheels[0]["url"], asset_name=wheels[0]["name"])
        return info

    def apply(self, info: UpdateInfo, log: Callable = None) -> str:
        log = log or (lambda s: None)
        name = info.detail["asset_name"]
        with tempfile.TemporaryDirectory(prefix="strata-update-") as tmp:
            dest = Path(tmp) / name
            log(f"Downloading {name}...")
            with self._request(info.detail["asset"], accept="application/octet-stream", timeout=120) as r, \
                    open(dest, "wb") as fh:
                shutil.copyfileobj(r, fh)
            pip_install(["--upgrade", f"{dest}{_extras_suffix()}"], log)
        return info.latest


# ----------------------------------------------------------------------------- a folder of wheels
class FolderSource:
    kind = "folder"

    def __init__(self, folder):
        self.folder = Path(folder).expanduser()

    def describe(self) -> str:
        return f"wheel folder {self.folder}"

    def _wheels(self) -> list:
        out = []
        for f in self.folder.glob("strata_ions-*.whl"):
            m = re.match(r"strata_ions-([^-]+)-", f.name)
            if m:
                out.append((vkey(m.group(1)), m.group(1), f))
        return sorted(out)

    def check(self, interactive=False) -> UpdateInfo:
        info = UpdateInfo("folder", self.describe())
        if not self.folder.is_dir():
            info.error = f"the folder {self.folder} cannot be found (is the drive connected?)"
            return info
        wheels = self._wheels()
        if not wheels:
            info.latest = info.current
            return info
        _, version, path = wheels[-1]
        info.latest, info.key = version, version
        info.detail = {"wheel": str(path)}
        if vkey(version) > vkey(info.current):
            info.available = True
            log_file = self.folder / "CHANGELOG.md"
            if log_file.exists():
                info.notes = changelog_since(log_file.read_text(encoding="utf-8", errors="replace"), info.current)
        return info

    def apply(self, info: UpdateInfo, log: Callable = None) -> str:
        pip_install(["--upgrade", f"{info.detail['wheel']}{_extras_suffix()}"], log)
        return info.latest


# ----------------------------------------------------------------------------- checking and installing
def check(interactive=False, source=None) -> UpdateInfo:
    src = source or detect_source()
    if src is None:
        return UpdateInfo("none", "nowhere", error="STRATA does not know where to get updates from; see "
                          "'strata update --help'")
    info = src.check(interactive=interactive)
    _save_state(last_check=time.time(), last_result=info.to_dict())
    return info


def install(info: UpdateInfo, log: Callable = None, source=None) -> str:
    """Install the update found by check(); returns the version now installed."""
    if info.blocked:
        raise UpdateError(info.blocked)
    src = source or detect_source()
    if src is None or src.kind != info.source:
        raise UpdateError("the update source changed since the check; check again")
    version = src.apply(info, log)
    _save_state(last_install=time.time(), installed=version)
    return version


class BackgroundCheck(threading.Thread):
    """Runs check() in a daemon thread; .info is set when it finishes."""

    def __init__(self, source=None):
        super().__init__(daemon=True, name="strata-update-check")
        self.source = source
        self.info: Optional[UpdateInfo] = None

    def run(self):
        try:
            self.source = self.source or detect_source()
            self.info = check(source=self.source)
        except Exception as e:  # never let a failed check disturb the program
            self.info = UpdateInfo("none", "", error=str(e))


def restart_command() -> list:
    """How to start the desktop app again after an update."""
    return [sys.executable, "-m", "strata.gui"]


def spawn_detached(cmd) -> None:
    """Start a program that outlives this one (a new copy of the app after an update)."""
    kw = {"close_fds": True, "cwd": str(Path.home())}
    if sys.platform == "win32":
        base = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(cmd, creationflags=base | 0x01000000, **kw)  # | CREATE_BREAKAWAY_FROM_JOB
            return
        except OSError:  # the job this process runs in does not allow breaking away
            subprocess.Popen(cmd, creationflags=base, **kw)
            return
    subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **kw)


# ----------------------------------------------------------------------------- the command line's daily check
def wants_auto_check(subcommand: Optional[str], argv, interactive: bool) -> bool:
    if not interactive or subcommand in (None, "update", "gui", "shortcut", "schema"):
        return False
    if any(a in ("--json", "-q", "--quiet", "-h", "--help", "--version") for a in argv):
        return False
    return auto_check_enabled() and check_due(24)


def short_notes(notes: str, n: int = 8) -> str:
    """The first lines of the notes, for a terminal: without headings or markdown emphasis."""
    lines = [re.sub(r"\*\*|`", "", ln.rstrip()) for ln in (notes or "").splitlines()
             if ln.strip() and not ln.startswith("#")]
    more = len(lines) - n
    return "\n".join("  " + ln for ln in lines[:n]) + (f"\n  ... and {more} more" if more > 0 else "")
