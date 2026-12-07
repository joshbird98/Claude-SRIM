# Updating STRATA

STRATA checks for new versions itself and installs them with one click or one key press.

- **Desktop app:** a bar appears at the top of the window when a newer STRATA is available.
  Click **Update now** and keep working while it gets ready, then click **Restart now**: STRATA
  closes, installs the update and opens again where you left off. If you click *Later*
  instead, the update installs when you next close STRATA.
- **Command line:** `strata update` says what is new and asks `Update now? [Y/n]`. Ordinary
  commands (`strata run`, `strata batch` ...) also check once a day in the background and ask
  at the end, but only when you are typing at a terminal, never in scripts or with `--json`.

```text
> strata update
Checking git clone at C:\Users\lenovo\Claude-SRIM...
STRATA 0.5.1 is available (you have 0.5.0).
What's new:
  - Molecular ions. Type a molecule as the ion: N2, 15N2, 13CO2, BF2, CN, C2N3.
    Each atom gets its share of the energy by mass, and STRATA follows them all from the same
  ...
Update now? [Y/n]:
  Moving C:\Users\lenovo\Claude-SRIM forward to origin/main...
  The version or the dependencies changed: reinstalling.
STRATA 0.3.1 will be installed as soon as this command ends (strata.exe is running, and Windows
cannot replace a running program). It takes a few seconds; the details go to
C:\Users\lenovo\AppData\Roaming\STRATA\update.log.
```

On Windows, a program cannot be replaced while it is running, and `strata.exe` is running the
very command that updates it. So the last step, reinstalling with `pip`, is handed to a small
helper that waits until STRATA has closed (a second or so for a command, until you close the
app), then installs and writes `update.log`. The next `strata update`, or the app's status
bar, says whether it worked. Updates that only bring new code, without a new version
number, finish straight away.

Where the update comes from depends on how STRATA was installed.

## A git clone (your own computer)

If STRATA was installed with `pip install -e ".[gui]"` in a clone of the repository, there is
nothing to set up. STRATA fetches the branch the clone follows (`main`) using your usual git
login, moves the clone forward to it, and runs `pip` again only when the version number or the
dependencies changed. Commits between releases count as updates too, so you get fixes as soon
as they are pushed.

It never merges or overwrites your own work. If you have edited a file that the update also
changes, or made commits of your own, it says so and leaves the clone alone; the message gives
the git commands to sort it out.

!!! note "The first time"
    Versions before 0.3.0 cannot update themselves, so get 0.3.0 by hand once. Close the app,
    then in a Command Prompt:

    ```bash
    cd C:\Users\lenovo\Claude-SRIM
    git pull
    pip install -e ".[gui]"
    ```

## A wheel install (another computer)

A computer that installed STRATA from a wheel ([Installing on another computer](installing.md))
updates from the repository's GitHub *Releases*: every new version that passes the tests is
published there with its wheel. While the repository is private, STRATA needs a read-only
access token to see them. Alternatively, it can take new wheels from a folder.

### With a GitHub token (automatic)

1. On GitHub, open *Settings → Developer settings → Personal access tokens → Fine-grained
   tokens* and click **Generate new token**.
2. Give it a name (for example *STRATA updates on the lab PC*) and an expiry date.
3. Under *Repository access* choose **Only select repositories** and pick `Claude-SRIM`.
4. Under *Permissions → Repository permissions*, set **Contents** to **Read-only**. Nothing
   else is needed.
5. Generate it, copy it (it starts with `github_pat_`), and on the other computer run:

    ```bash
    strata update --token github_pat_...
    ```

    or paste it into *Help → Check for updates* in the app.

The token is saved in STRATA's settings file on that computer (see below). It can only read
this one repository, and you can revoke it on GitHub at any time. To remove it from the
computer, run `strata update --token none`. The `STRATA_GITHUB_TOKEN` environment variable
works too.

### With a folder of wheels

Put new `strata_ions-*.whl` files in a folder that the other computer can see, such as a
shared network drive or a synced OneDrive or SharePoint folder, and tell STRATA once:

```bash
strata update --folder "S:\Shared\STRATA"
```

STRATA then offers the newest wheel in that folder whenever it is newer than the installed
version. A `CHANGELOG.md` next to the wheels is shown as *What's new*.

### By hand

Download the wheel from the latest release and install it as described in
[Installing on another computer](installing.md#updating).

## Automatic checks

| | |
|---|---|
| When | The app checks a few seconds after it starts, then every 12 hours. Interactive commands check at most once a day. |
| What it sends | Only the request to GitHub (or a look in your folder); nothing about your runs. |
| *Not now* | The app asks again tomorrow; at the command line, answering `n` skips that update for a week. |
| Turn off | `strata update --auto-check off`, the tick box in *Help → Check for updates*, or set the environment variable `STRATA_NO_UPDATE_CHECK=1`. Automatic checks are always off on CI servers. |

`strata update` always works, whatever these settings are. `strata info` shows where updates
come from and whether automatic checks are on.

## Options

```text
strata update               check, show what's new, ask Y/n
strata update --yes         install without asking (for scripts)
strata update --check       only check
strata update --json        the result as JSON
strata update --token T     save a GitHub token ('none' removes it)
strata update --folder F    save a folder of wheels ('none' removes it)
strata update --source S    auto (default), git, github, folder or none
strata update --auto-check on|off
```

Settings live in `%APPDATA%\STRATA\config.json` on Windows (`~/.config/strata/config.json` on
Linux), next to the choice of library folder.

## How a release is made

Raising `__version__` in `src/strata/__init__.py` (with a section in `CHANGELOG.md`) and pushing
it to `main` is all it takes. Once the tests pass on Linux and Windows, GitHub Actions tags the
commit `v<version>` and publishes a release with the wheel and the Claude skill
(`strata-ion-implant.skill`). Its notes are that version's section of `CHANGELOG.md`, which
the app shows as *What's new*.

## If something goes wrong

- **"git could not check for updates"**: no network, or git cannot log in to GitHub. Run
  `git fetch` in the clone to see git's own message. A check started by STRATA in the
  background never asks for a password, but `strata update` and the app's *Check for
  updates* can show git's usual login window.
- **"GitHub refused the access token"**: it has expired or was revoked. Make a new one and run
  `strata update --token ...` again.
- **"pip could not install the update"**: the message ends with pip's own explanation. On
  Windows, close other programs that use STRATA's Python (another copy of the app, a Python
  console with `import strata`) and try again.
- **"The code was updated to X, but reinstalling it failed"**: the clone is already up to date;
  finish with the `pip install -e` command the message gives.

- **"The last update did not finish"** (shown by the app or by `strata update`): the helper
  that installs updates after STRATA closes could not run `pip`. The reason is at the end of
  `update.log`, next to the settings file. The most common one is another STRATA window still
  open; close every copy of STRATA and run `strata update` again.
