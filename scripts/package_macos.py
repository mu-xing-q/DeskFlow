"""构建 macOS 独立 DeskFlow.app 应用包，并附带第三方依赖许可声明。"""

from importlib.metadata import PackageNotFoundError, distribution
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "deskflow-macos"
DIST = ROOT / "dist"
BUNDLE = DIST / "DeskFlow.app"


def make_icns() -> Path:
    """使用 Qt 渲染矢量品牌图标并通过 macOS iconutil 生成 .icns。"""
    sys.path.insert(0, str(ROOT))
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QApplication
    from app.ui.icons import icon
    from app.ui.theme import LIGHT

    iconset = BUILD / "deskflow.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True, exist_ok=True)

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication([])
    for size in (16, 32, 128, 256, 512):
        normal = icon("brand", "#FFFFFF", size, LIGHT.action).pixmap(QSize(size, size))
        retina = icon("brand", "#FFFFFF", size * 2, LIGHT.action).pixmap(QSize(size * 2, size * 2))
        normal.save(str(iconset / f"icon_{size}x{size}.png"), "PNG")
        retina.save(str(iconset / f"icon_{size}x{size}@2x.png"), "PNG")
    app.quit()
    os.environ.pop("QT_QPA_PLATFORM", None)

    icns_path = BUILD / "deskflow.icns"
    subprocess.run(["/usr/bin/iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True)
    return icns_path


def copy_notices() -> None:
    notices = BUNDLE / "Contents" / "Resources" / "licenses"
    notices.mkdir(parents=True, exist_ok=True)
    versions = [f"Python {sys.version.split()[0]}"]
    packages = ("PySide6-Essentials", "shiboken6", "psutil", "cryptography", "cffi", "pycparser", "PyInstaller")
    for name in packages:
        try:
            package = distribution(name)
        except PackageNotFoundError:
            continue
        versions.append(f"{name} {package.version}")
        folder = notices / name
        folder.mkdir(exist_ok=True)
        for entry in package.files or ():
            if not any("dist-info" in segment for segment in entry.parts):
                continue
            upper = entry.name.upper()
            if not any(word in upper for word in ("LICENSE", "COPYING", "NOTICE")):
                continue
            source = package.locate_file(entry)
            if source.is_file():
                shutil.copyfile(source, folder / entry.name)
    (notices / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")


def update_plist_version() -> None:
    """将 app.__version__ 写入 DeskFlow.app/Contents/Info.plist。"""
    sys.path.insert(0, str(ROOT))
    from app import __version__

    plist_path = BUNDLE / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return
    with plist_path.open("rb") as handle:
        info = plistlib.load(handle)
    info["CFBundleShortVersionString"] = __version__
    info["CFBundleVersion"] = __version__
    info["NSHighResolutionCapable"] = True
    with plist_path.open("wb") as handle:
        plistlib.dump(info, handle)


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("请在 macOS 上运行此打包脚本。")
    BUILD.mkdir(parents=True, exist_ok=True)
    icns = make_icns()
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
        "--name", "DeskFlow",
        "--osx-bundle-identifier", "com.deskflow.app",
        "--distpath", str(DIST),
        "--workpath", str(BUILD / "work"),
        "--specpath", str(BUILD),
        "--icon", str(icns),
        str(ROOT / "main.py"),
    ], cwd=ROOT, check=True)
    update_plist_version()
    copy_notices()
    print(BUNDLE)


if __name__ == "__main__":
    main()
