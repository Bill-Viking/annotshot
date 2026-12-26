"""Build the Mac single-window reader for source runs or the app bundle."""
from pathlib import Path
import platform
import subprocess
import sys

if __name__ == "__main__":
    source = Path(__file__).with_name("window.m")
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else source.parent.parent / "build"
    target.mkdir(parents=True, exist_ok=True)
    name = "libAnnotshotWindow.dylib"
    subprocess.run(["/usr/bin/xcrun", "clang", "-dynamiclib", "-fobjc-arc", "-O2",
                    "-arch", platform.machine(), "-mmacosx-version-min=12.0",
                    "-framework", "Foundation", "-framework", "CoreGraphics",
                    "-weak_framework", "ScreenCaptureKit", "-install_name", "@rpath/" + name,
                    str(source), "-o", str(target / name)], check=True)
