"""Shortcuts that start the desktop app like any other program.

On Windows, ``strata shortcut`` puts "STRATA" in the Start menu (and optionally on the
desktop), with the STRATA icon. Windows Search then finds it, and it can be pinned to the
taskbar or Start. The shortcut carries the same application ID as the running app, so a
pinned icon and the open window share one taskbar button.

On Linux it writes a ``.desktop`` file, which puts STRATA in the applications menu.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_ID = "STRATA.desktop"  # also set by strata.gui.main for the running process
NAME = "STRATA"
DESCRIPTION = "STRATA: ion implantation, ranges and damage (SRIM physics)"


def icon_file(kind: str = "ico") -> Path:
    return Path(__file__).resolve().parent / "gui" / f"strata.{kind}"


def gui_command() -> tuple:
    """(program, arguments) that start the desktop app without a console window."""
    exe = shutil.which("strata-gui")
    if exe:
        return str(Path(exe).resolve()), ""
    py = Path(sys.executable)
    if sys.platform == "win32":
        pyw = py.with_name("pythonw.exe")
        if pyw.exists():
            py = pyw
    return str(py), "-m strata.gui"


# ----------------------------------------------------------------------------- Windows
def _known_folder(csidl: int, fallback: Path) -> Path:
    try:
        import ctypes
        from ctypes import wintypes

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    except Exception:
        pass
    return fallback


def start_menu_folder() -> Path:
    appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    return _known_folder(0x0002, appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs")  # CSIDL_PROGRAMS


def desktop_folder() -> Path:
    return _known_folder(0x0010, Path.home() / "Desktop")  # CSIDL_DESKTOPDIRECTORY


class _Com:
    """Just enough COM, through ctypes, to write and read shell links (no extra packages)."""

    CLSID_ShellLink = "{00021401-0000-0000-C000-000000000046}"
    IID_IShellLinkW = "{000214F9-0000-0000-C000-000000000046}"
    IID_IPersistFile = "{0000010B-0000-0000-C000-000000000046}"
    IID_IPropertyStore = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
    PKEY_AppUserModel_ID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)
    VT_LPWSTR = 31

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ct = ctypes
        self.ole32 = ctypes.WinDLL("ole32")
        self.ole32.CoInitializeEx.restype = ctypes.c_long
        self.ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        self.ole32.CoCreateInstance.restype = ctypes.c_long
        self.ole32.CLSIDFromString.restype = ctypes.c_long
        self.ole32.PropVariantClear.restype = ctypes.c_long

        class GUID(ctypes.Structure):
            _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

        class PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

        class PROPVARIANT(ctypes.Structure):
            _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                        ("r3", ctypes.c_ushort), ("p", ctypes.c_void_p), ("p2", ctypes.c_void_p)]

        self.GUID, self.PROPERTYKEY, self.PROPVARIANT = GUID, PROPERTYKEY, PROPVARIANT
        hr = self.ole32.CoInitializeEx(None, 0x2)  # apartment threaded
        self._uninit = hr in (0, 1)  # S_OK or S_FALSE need a matching CoUninitialize

    def close(self):
        if self._uninit:
            self.ole32.CoUninitialize()
            self._uninit = False

    def guid(self, s):
        g = self.GUID()
        hr = self.ole32.CLSIDFromString(self.ct.c_wchar_p(s), self.ct.byref(g))
        if hr < 0:
            raise OSError(f"bad GUID {s}")
        return g

    def method(self, obj, index, *argtypes):
        ct = self.ct
        vtbl = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
        proto = ct.WINFUNCTYPE(ct.HRESULT, ct.c_void_p, *argtypes)
        fn = proto(vtbl[index])
        return lambda *args: fn(obj, *args)

    def query(self, obj, iid):
        ct = self.ct
        out = ct.c_void_p()
        self.method(obj, 0, ct.c_void_p, ct.POINTER(ct.c_void_p))(ct.byref(self.guid(iid)), ct.byref(out))
        return out

    def release(self, obj):
        if obj:
            ct = self.ct
            vtbl = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
            ct.WINFUNCTYPE(ct.c_ulong, ct.c_void_p)(vtbl[2])(obj)

    def new_link(self):
        ct = self.ct
        obj = ct.c_void_p()
        hr = self.ole32.CoCreateInstance(ct.byref(self.guid(self.CLSID_ShellLink)), None, 1,
                                         ct.byref(self.guid(self.IID_IShellLinkW)), ct.byref(obj))
        if hr < 0:
            raise OSError(f"CoCreateInstance(ShellLink) failed: 0x{hr & 0xFFFFFFFF:08X}")
        return obj

    def pkey(self):
        k = self.PROPERTYKEY()
        k.fmtid = self.guid(self.PKEY_AppUserModel_ID[0])
        k.pid = self.PKEY_AppUserModel_ID[1]
        return k


def create_windows_shortcut(lnk: Path, target: str, arguments: str = "", icon: str = "", workdir: str = "",
                            description: str = "", app_id: str = "") -> Path:
    com = _Com()
    ct = com.ct
    W = ct.c_wchar_p
    link = ps = pf = None
    try:
        link = com.new_link()
        com.method(link, 20, W)(target)  # SetPath
        com.method(link, 11, W)(arguments)  # SetArguments
        if workdir:
            com.method(link, 9, W)(workdir)  # SetWorkingDirectory
        if description:
            com.method(link, 7, W)(description[:259])  # SetDescription
        if icon:
            com.method(link, 17, W, ct.c_int)(icon, 0)  # SetIconLocation
        if app_id:
            ps = com.query(link, com.IID_IPropertyStore)
            key = com.pkey()
            text = ct.create_unicode_buffer(app_id)
            pv = com.PROPVARIANT()
            pv.vt = com.VT_LPWSTR
            pv.p = ct.cast(text, ct.c_void_p)
            com.method(ps, 6, ct.c_void_p, ct.c_void_p)(ct.byref(key), ct.byref(pv))  # SetValue
            com.method(ps, 7)()  # Commit
        pf = com.query(link, com.IID_IPersistFile)
        lnk = Path(lnk)
        lnk.parent.mkdir(parents=True, exist_ok=True)
        com.method(pf, 6, W, ct.c_int)(str(lnk), 1)  # Save
    finally:
        for o in (pf, ps, link):
            com.release(o)
        com.close()
    return lnk


def read_windows_shortcut(lnk: Path) -> dict:
    """Target, arguments, icon and application ID of a .lnk file."""
    com = _Com()
    ct = com.ct
    W = ct.c_wchar_p
    link = ps = pf = None
    try:
        link = com.new_link()
        pf = com.query(link, com.IID_IPersistFile)
        com.method(pf, 5, W, ct.c_ulong)(str(lnk), 0)  # Load
        buf = ct.create_unicode_buffer(1024)
        com.method(link, 3, W, ct.c_int, ct.c_void_p, ct.c_ulong)(ct.cast(buf, W), 1024, None, 0)  # GetPath
        target = buf.value
        com.method(link, 10, W, ct.c_int)(ct.cast(buf, W), 1024)  # GetArguments
        args = buf.value
        idx = ct.c_int()
        com.method(link, 16, W, ct.c_int, ct.POINTER(ct.c_int))(ct.cast(buf, W), 1024, ct.byref(idx))
        icon = buf.value
        ps = com.query(link, com.IID_IPropertyStore)
        key = com.pkey()
        pv = com.PROPVARIANT()
        com.method(ps, 5, ct.c_void_p, ct.c_void_p)(ct.byref(key), ct.byref(pv))  # GetValue
        app_id = ct.wstring_at(pv.p) if pv.vt == com.VT_LPWSTR and pv.p else ""
        com.ole32.PropVariantClear(ct.byref(pv))
    finally:
        for o in (ps, pf, link):
            com.release(o)
        com.close()
    return {"target": target, "arguments": args, "icon": icon, "app_id": app_id}


# ----------------------------------------------------------------------------- Linux
def linux_desktop_file() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    return base / "applications" / "strata.desktop"


def _desktop_entry(target, args) -> str:
    cmd = f'"{target}"' + (f" {args}" if args else "")
    return (f"[Desktop Entry]\nType=Application\nName={NAME}\nComment={DESCRIPTION}\nExec={cmd} %f\n"
            f"Icon={icon_file('png')}\nTerminal=false\nCategories=Science;Physics;Education;\n"
            "MimeType=application/toml;\nStartupWMClass=strata-gui\n")


# ----------------------------------------------------------------------------- public
def install(desktop: bool = False, start_menu_dir=None, desktop_dir=None) -> list:
    """Create the shortcut(s); returns the files written."""
    target, args = gui_command()
    written = []
    if sys.platform == "win32":
        work = str(Path.home())
        places = [Path(start_menu_dir) if start_menu_dir else start_menu_folder()]
        if desktop:
            places.append(Path(desktop_dir) if desktop_dir else desktop_folder())
        for folder in places:
            written.append(create_windows_shortcut(folder / f"{NAME}.lnk", target, args, str(icon_file("ico")), work,
                                                   DESCRIPTION, APP_ID))
        return written
    if sys.platform.startswith("linux"):
        f = Path(start_menu_dir) / "strata.desktop" if start_menu_dir else linux_desktop_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(_desktop_entry(target, args), encoding="utf-8")
        f.chmod(0o755)
        written.append(f)
        if desktop:
            d = Path(desktop_dir) if desktop_dir else Path.home() / "Desktop"
            if d.exists():
                g = d / "strata.desktop"
                g.write_text(_desktop_entry(target, args), encoding="utf-8")
                g.chmod(0o755)
                written.append(g)
        return written
    raise OSError("shortcuts are only made on Windows and Linux; on macOS start the app with 'strata-gui'")


def remove(start_menu_dir=None, desktop_dir=None) -> list:
    removed = []
    if sys.platform == "win32":
        cands = [Path(start_menu_dir or start_menu_folder()) / f"{NAME}.lnk",
                 Path(desktop_dir or desktop_folder()) / f"{NAME}.lnk"]
    else:
        cands = [Path(start_menu_dir) / "strata.desktop" if start_menu_dir else linux_desktop_file(),
                 Path(desktop_dir or Path.home() / "Desktop") / "strata.desktop"]
    for f in cands:
        if f.exists():
            f.unlink()
            removed.append(f)
    return removed
