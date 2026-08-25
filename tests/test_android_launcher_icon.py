from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "android" / "app" / "src" / "main" / "res"
DENSITIES = ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _png(density: str, name: str) -> Path:
    return RES / f"mipmap-{density}" / name


def test_required_mipmap_launcher_icons_exist() -> None:
    for density in DENSITIES:
        for name in ("ic_launcher.png", "ic_launcher_round.png"):
            path = _png(density, name)
            assert path.is_file(), f"missing {path.relative_to(ROOT)}"
            data = path.read_bytes()
            assert data.startswith(PNG_MAGIC)
            assert len(data) > 32


def test_launcher_icon_bytes_are_identical_across_mipmaps() -> None:
    canonical = hashlib.sha256(_png("xxxhdpi", "ic_launcher.png").read_bytes()).hexdigest()
    for density in DENSITIES:
        for name in ("ic_launcher.png", "ic_launcher_round.png"):
            digest = hashlib.sha256(_png(density, name).read_bytes()).hexdigest()
            assert digest == canonical


def test_manifest_uses_mipmap_launcher_icons() -> None:
    manifest = (ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(
        encoding="utf-8"
    )
    assert 'android:icon="@mipmap/ic_launcher"' in manifest
    assert 'android:roundIcon="@mipmap/ic_launcher_round"' in manifest
    assert "@drawable/ic_launcher" not in manifest


def test_identity_and_packaging_workflow_unchanged() -> None:
    gradle = (ROOT / "android" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    assert 'applicationId = "com.krypton.jarvis"' in gradle
    assert 'versionName = "29.0.0"' in gradle
    assert "versionCode = 29" in gradle
    workflow = (ROOT / ".github" / "workflows" / "build-apk.yml").read_text(encoding="utf-8")
    assert "name: Build APK" in workflow
    assert "assembleDebug" in workflow
    assert "krypton-29.0.0-debug.apk" in workflow
