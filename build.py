"""Build and sign a macOS app using the current Python environment."""
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "src"
BUILD = ROOT / "build"
APP_NAME = "Agenten-Zentrale.app"
RESOURCES = (
    "backend.py", "runtime_config.py", "skill_links.py", "chat_monitor.py",
    "index.html", "team.js", "team.css", "skills.js", "skills.css",
    "editor.js", "chat_monitor.js",
)

# ICNS stores the generated PNG images in tagged chunks.
ICON_TYPES = {
    "icon_16x16": b"icp4", "icon_16x16@2x": b"ic11",
    "icon_32x32": b"icp5", "icon_32x32@2x": b"ic12",
    "icon_128x128": b"ic07", "icon_128x128@2x": b"ic13",
    "icon_256x256": b"ic08", "icon_256x256@2x": b"ic14",
    "icon_512x512": b"ic09", "icon_512x512@2x": b"ic10",
}


def pack_icon(iconset, destination):
    chunks = bytearray()
    for image, tag in ICON_TYPES.items():
        png = (iconset / f"{image}.png").read_bytes()
        chunks.extend(struct.pack(">4sI", tag, len(png) + 8))
        chunks.extend(png)
    destination.write_bytes(struct.pack(">4sI", b"icns", len(chunks) + 8) + chunks)


def main():
    if sys.platform != "darwin" or sys.version_info < (3, 11):
        raise SystemExit("Der Build benötigt macOS und Python 3.11 oder neuer.")
    try:
        import tomlkit
        import yaml
    except ImportError as exc:
        raise SystemExit("Bitte zuerst die Pakete aus requirements.txt in dieser Umgebung installieren.") from exc

    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        staging = Path(temp)
        bundle = staging / APP_NAME
        resources = bundle / "Contents" / "Resources"
        binaries = bundle / "Contents" / "MacOS"
        resources.mkdir(parents=True)
        binaries.mkdir()
        for filename in RESOURCES:
            shutil.copyfile(SOURCE / filename, resources / filename)

        # A local module cache also works with a read-only system toolchain.
        module_cache = BUILD / "swift-module-cache"
        subprocess.run([
            "swiftc", "-target", f"{platform.machine()}-apple-macos13.0",
            "-module-cache-path", module_cache, SOURCE / "App.swift",
            "-o", binaries / "AgentenZentrale", "-framework", "Cocoa", "-framework", "WebKit",
        ], check=True)
        iconset = staging / "AppIcon.iconset"
        subprocess.run(["swift", "-module-cache-path", module_cache, SOURCE / "Icon.swift", iconset], check=True)
        pack_icon(iconset, resources / "AppIcon.icns")

        with (bundle / "Contents" / "Info.plist").open("wb") as plist:
            plistlib.dump({
                "CFBundleName": "Agenten-Zentrale",
                "CFBundleDisplayName": "Agenten-Zentrale",
                "CFBundleIdentifier": "org.agentenzentrale.desktop",
                "CFBundleExecutable": "AgentenZentrale",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": "2.0.18",
                "CFBundleVersion": "1",
                "LSMinimumSystemVersion": "13.0",
                "NSHighResolutionCapable": True,
                "CFBundleIconFile": "AppIcon",
                # This value belongs to the locally built app. Preserve the venv entry point.
                "BackendPython": sys.executable,
            }, plist)
        subprocess.run(["codesign", "--force", "--sign", "-", bundle], check=True)
        subprocess.run(["codesign", "--verify", "--strict", bundle], check=True)
        destination = BUILD / APP_NAME
        if destination.exists():
            destination.rename(staging / "previous.app")
        bundle.rename(destination)
        print(destination)


if __name__ == "__main__":
    main()
