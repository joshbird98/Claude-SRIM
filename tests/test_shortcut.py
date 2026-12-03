"""Start-menu shortcuts for the desktop app."""

import sys

import pytest

from strata import shortcut as sc


def test_icon_files_are_packaged():
    assert sc.icon_file("ico").exists() and sc.icon_file("png").exists()
    assert sc.icon_file("ico").read_bytes()[:4] == b"\x00\x00\x01\x00"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shell links")
def test_windows_shortcut_round_trip(tmp_path):
    made = sc.install(desktop=True, start_menu_dir=tmp_path / "start", desktop_dir=tmp_path / "desk")
    assert [f.name for f in made] == ["STRATA.lnk", "STRATA.lnk"]
    info = sc.read_windows_shortcut(made[0])
    target, args = sc.gui_command()
    assert info["target"].lower() == target.lower()
    assert info["arguments"] == args
    assert info["icon"].lower().endswith("strata.ico")
    assert info["app_id"] == sc.APP_ID
    assert len(sc.remove(start_menu_dir=tmp_path / "start", desktop_dir=tmp_path / "desk")) == 2


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="freedesktop menu entry")
def test_linux_desktop_entry(tmp_path):
    (f,) = sc.install(start_menu_dir=tmp_path)
    text = f.read_text()
    assert "Name=STRATA" in text and "Exec=" in text and str(sc.icon_file("png")) in text
    assert sc.remove(start_menu_dir=tmp_path, desktop_dir=tmp_path / "none") == [f]
