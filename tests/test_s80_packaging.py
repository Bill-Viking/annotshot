"""What the packaged program carries: Windows file details, no network library."""
import ast

import pytest

import annotshot
from test_s73_roundC_about import INSTANT, ROOT, spec_build


def test_windows_file_details_carry_the_version(monkeypatch, tmp_path):
    seen, _ = spec_build(monkeypatch, tmp_path / "build", INSTANT, "win32")
    source = seen["namespace"]["version_file"].read_text(encoding="utf-8")
    call = ast.parse(source, mode="eval").body       # PyInstaller evaluates it
    fixed = {k.arg: ast.literal_eval(k.value) for k in call.keywords[0].value.keywords}
    numbers = tuple(int(n) for n in annotshot.__version__.split(".")) + (0,)
    assert fixed == {"filevers": numbers, "prodvers": numbers}
    strings = dict(ast.literal_eval(ast.Tuple(node.args, ast.Load()))
                   for node in ast.walk(call) if isinstance(node, ast.Call)
                   and node.func.id == "StringStruct")
    assert strings["ProductName"] == strings["FileDescription"] == "Annotshot"
    assert strings["ProductVersion"] == strings["FileVersion"] == annotshot.__version__
    manufacturer = (ROOT / "packaging/annotshot.wxs").read_text(encoding="utf-8")
    assert f'Manufacturer="{strings["CompanyName"]}"' in manufacturer


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_other_systems_have_no_windows_details(monkeypatch, tmp_path, platform):
    seen, _ = spec_build(monkeypatch, tmp_path / "build", INSTANT, platform)
    assert seen["namespace"]["version_file"] is None


def test_the_package_leaves_the_network_library_out(monkeypatch, tmp_path):
    spec = (ROOT / "packaging/annotshot.spec").read_text(encoding="utf-8")
    excludes = next(k.value for node in ast.walk(ast.parse(spec))
                    if isinstance(node, ast.Call) for k in node.keywords
                    if k.arg == "excludes")
    assert "PySide6.QtNetwork" in ast.literal_eval(excludes)
    seen, _ = spec_build(monkeypatch, tmp_path / "build", INSTANT)
    kept = [("PySide6/Qt6Gui.dll", "", "BINARY"), ("PySide6/plugins/platforms/qwindows.dll", "", "BINARY")]
    out = [(name, "", "BINARY") for name in (
        "PySide6/Qt6Network.dll", "PySide6/plugins/generic/qtuiotouchplugin.dll",
        "PySide6/Qt/lib/QtNetwork.framework/Versions/A/QtNetwork",
        "PySide6/Qt/plugins/platforms/libqvnc.so", "libQt6Network.so.6")]
    assert seen["namespace"]["without_network"](kept + out) == kept
