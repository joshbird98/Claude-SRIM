# Installing on another computer

STRATA installs from a single file, the *wheel* (`strata_ions-<version>-py3-none-any.whl`),
so the other computer does not need git or access to the repository.

## Get the wheel

- **From GitHub:** every new version is published as a release. Open the repository's
  *Releases* page (on the right of its front page) and download `strata_ions-<version>-py3-none-any.whl`
  from the latest one. Between releases, every push also builds one: open the *Actions* tab,
  click the latest successful *tests* run, and download **strata-wheel** under *Artifacts*.
- **Build it yourself** in your clone: `pip wheel --no-deps -w dist .` puts it in `dist/`.

Copy it to the other computer by USB stick, OneDrive, email and so on.

## Install it

1. Install Python 3.10 to 3.13 from [python.org](https://www.python.org/downloads/windows/).
   On the first screen of the installer, tick **Add python.exe to PATH**.
2. Open a Command Prompt in the folder with the wheel (in File Explorer, type `cmd` in the
   address bar and press Enter) and run:

    ```bash
    pip install "strata_ions-0.5.1-py3-none-any.whl[gui]"
    strata shortcut
    ```

    Use the file name of your wheel. The first command needs the internet, to fetch numpy,
    numba, PySide6 and the other packages STRATA uses (a few hundred MB). The second puts
    STRATA in the Start menu.
3. Press the Windows key, type **STRATA**, and right-click it to pin it to the taskbar.

The first run compiles the simulation engine, which takes about a minute. The help guide is
built into the app (*Help*), so it works without the repository too.

## Updating

STRATA can update itself: run `strata update`, or use *Help → Check for updates* in the app.
On a computer without your git login it needs to be told where to look once, either a
read-only GitHub token or a folder where you put new wheels. See [Updating STRATA](updating.md).

By hand: install the newer wheel the same way. If it has the same version number as the one
already installed, add `--force-reinstall --no-deps`:

```bash
pip install --force-reinstall --no-deps strata_ions-0.5.1-py3-none-any.whl
```

## Notes

- Runs are saved in the [library](library.md) in that computer's `Documents/STRATA`. To share
  one library between computers, point both at a synced folder (*Change folder…* on the
  Library page, or `strata library path --set FOLDER`). Avoid running on both computers into the
  same experiment at the same moment while the folder is syncing.
- The electronic stopping tables are derived from SRIM-2013 and follow SRIM's terms: free for
  personal, non-commercial and academic use (see `NOTICE.md`).
- A one-click Windows installer that does not need Python at all is planned (see the
  [plan](plan.md)).
