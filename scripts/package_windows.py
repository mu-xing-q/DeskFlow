"""Build the Windows x64 DeskFlow folder and include bundled dependency notices."""

from importlib.metadata import distribution
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "deskflow"
OUTPUT = ROOT / "dist" / "DeskFlow"


def make_icon():
    sys.path.insert(0, str(ROOT))
    from app.ui.app_icon import write_app_icon

    path = BUILD / "DeskFlow-mushroom.ico"
    write_app_icon(path)
    return path


def version_file():
    from app import __version__

    path = BUILD / "version.txt"
    version = tuple(map(int, __version__.split("."))) + (0,)
    path.write_text(f"""VSVersionInfo(
    ffi=FixedFileInfo(filevers={version!r}, prodvers={version!r}, mask=0x3f, flags=0,
        OS=0x40004, fileType=0x1, subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable('040904B0', [
        StringStruct('FileDescription', 'DeskFlow Desktop Assistant'),
        StringStruct('FileVersion', '{__version__}'),
        StringStruct('ProductName', 'DeskFlow'),
        StringStruct('ProductVersion', '{__version__}'),
    ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)""", encoding="utf-8")
    return path


def copy_notices():
    notices = OUTPUT / "licenses"
    notices.mkdir(exist_ok=True)
    versions = []
    packages = ("PySide6-Essentials", "shiboken6", "psutil", "pywin32", "cryptography", "cffi", "pycparser", "PyInstaller")
    for name in packages:
        package = distribution(name)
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
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        shutil.copyfile(python_license, notices / "Python-LICENSE.txt")
    versions.insert(0, f"Python {sys.version.split()[0]}")
    (notices / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")


def main():
    if sys.platform != "win32":
        raise SystemExit("Run this script on Windows.")
    BUILD.mkdir(parents=True, exist_ok=True)
    icon = make_icon()
    metadata = version_file()
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed",
        "--hidden-import", "win32timezone",
        "--name", "DeskFlow", "--distpath", str(OUTPUT.parent), "--workpath", str(BUILD / "work"),
        "--specpath", str(BUILD), "--icon", str(icon), "--version-file", str(metadata),
        str(ROOT / "main.py"),
    ], cwd=ROOT, check=True)
    copy_notices()
    shutil.copyfile(icon, OUTPUT / icon.name)
    print(OUTPUT / "DeskFlow.exe")


if __name__ == "__main__":
    main()
