"""Select PyInstaller release files and verify the packaged x86 bridge."""

import platform
from pathlib import Path, PureWindowsPath


def keep_file(entry):
    path = PureWindowsPath(entry[0])
    name = path.name.lower()
    if "PySide6" in path.parts:
        # No QML UI, Qt virtual keyboard, PDF reader or OpenGL rendering.
        # Keep the Qt Multimedia codecs, Windows platform and network backends.
        if name.startswith("qt6qml") or name in {
            "qtvirtualkeyboardplugin.dll", "qt6virtualkeyboard.dll", "qt6quick.dll",
            "qt6opengl.dll", "opengl32sw.dll", "qt6pdf.dll", "qpdf.dll",
        }:
            return False
        if path.parent.name == "translations" and name.endswith(".qm"):
            return name.endswith(("_zh_cn.qm", "_zh_tw.qm", "_en.qm"))
    if path.parent.name == "portaudio-binaries" and platform.machine().lower() == "amd64":
        return name in {"libportaudio64bit.dll", "libportaudio64bit-asio.dll"}
    return True


def bridge_files(root):
    """Ship the x86 subprocess separately from PyInstaller's x64 DLLs."""
    import pefile

    files = []
    for name in ("bridge.exe", "DiskRead.dll", "vcruntime140.dll"):
        path = Path(root) / "native" / name
        if not path.is_file():
            raise SystemExit(f"Missing x86 bridge dependency: {path}")
        with pefile.PE(str(path), fast_load=True) as pe:
            if pe.FILE_HEADER.Machine != 0x014C:
                raise SystemExit(f"Expected x86 (0x014C): {path}")
        files.append(("bridge/" + name, str(path), "DATA"))
    return files


def verify_bridge_packages(root):
    """Check both output formats, including the onefile extraction paths."""
    from PyInstaller.archive.readers import CArchiveReader

    dist = root / "dist"
    internal = dist / "DvrMangerTool" / "_internal"
    archive = CArchiveReader(str(dist / "DvrMangerTool.exe"))
    for name, source, _ in bridge_files(root):
        expected = Path(source).read_bytes()
        if (internal / name).read_bytes() != expected:
            raise SystemExit(f"Unexpected onedir file: {name}")
        if archive.extract(str(PureWindowsPath(name))) != expected:
            raise SystemExit(f"Unexpected onefile entry: {name}")


if __name__ == "__main__":
    verify_bridge_packages(Path(__file__).resolve().parents[1])
