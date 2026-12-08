"""
PS5 Firmware 13.60 Fake PKG (.pkg) Builder & USB Stager (for kstuff-ng 13.60 Package Installer).

Takes a compiled Unity 2022.3.5f1 PS5 loose build folder (Player/Build or Player/PackageFileCache):
  1. Verifies all 4 native ELF64 modules, IL2CPP global-metadata.dat, and packaged content.
  2. Normalizes Media/Modules/Il2cppUserAssemblies.prx -> Media/Modules/Il2CppUserAssemblies.prx (capital C).
  3. Applies optional 14-byte NativeReadCompatibility APR->pread fallback patch to a staging copy of eboot.bin
     (default ON so the .pkg works identically on kstuff-ng 13.60 Package Installer AND Kraken Mount).
  4. Stamps authored Assets/Settings/PS5/{param.json, icon0.png, pic0.png} (applicationDrmType="standard",
     titleId="PPSA88018", contentId="IV0000-PPSA88018_00-ECLIPSE000000000") and Media/eclipse-version.txt.
  5. Generates a deterministic <psproject fmt="gp5"> XML project and invokes FakeSdk prospero-pub-cmd.exe
     `img_create --verify` to produce `IV0000-PPSA88018_00-ECLIPSE000000000-A01000000-V0100.pkg`.
  6. Verifies the finished .pkg via `prospero-pub-cmd.exe img_info -v` and PS5Upload `/api/pkg/parse` (if live).
  7. When `--stage-usb F:\\` is passed, stages verified copies to BOTH:
       - `F:\\IV0000-PPSA88018_00-ECLIPSE000000000-A01000000-V0100.pkg` (Debug Settings > Package Installer)
       - `F:\\etaHEN\\pkgs\\IV0000-PPSA88018_00-ECLIPSE000000000-A01000000-V0100.pkg` (etaHEN Toolbox / PS5Upload)
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import urllib.error
import urllib.request
from xml.sax.saxutils import escape as xml_escape

import NativeReadCompatibility

PIPELINE_ROOT = Path(__file__).resolve().parent
WORKSPACE_ROOT = PIPELINE_ROOT.parent
TOOLCHAINS_ROOT = WORKSPACE_ROOT.parent / "EclipseToolchains"
DEFAULT_PUB_CMD = TOOLCHAINS_ROOT / "FakeSdk/Prospero/Tools/Publishing Tools/bin/prospero-pub-cmd.exe"
DEFAULT_PS5_SETTINGS = WORKSPACE_ROOT / "ProjectEclipse/Assets/Settings/PS5"
CANONICAL_PKG_NAME = "IV0000-PPSA88018_00-ECLIPSE000000000-A01000000-V0100.pkg"
PASSCODE_ZEROS = "0" * 32
REQUIRED_MODULES = {
    "eboot.bin",
    "sce_module/libc.prx",
    "Media/Modules/PS5Util.prx",
    "Media/Modules/Il2CppUserAssemblies.prx",
}


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_elf64_x86_64(path: Path) -> dict:
    with path.open("rb") as stream:
        hdr = stream.read(64)
    if len(hdr) < 64 or hdr[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<H", hdr, 18)[0] != 62:
        raise ValueError(f"Expected 64-bit little-endian x86-64 raw ELF for FPKG signing, got invalid header: {path}")
    elf_type = struct.unpack_from("<H", hdr, 16)[0]
    return {"path": str(path), "elfType": hex(elf_type), "bytes": path.stat().st_size}


def try_ps5upload_parse(pkg_path: Path, api_base: str = "http://127.0.0.1:19113") -> dict | None:
    req = urllib.request.Request(
        f"{api_base}/api/pkg/parse",
        data=json.dumps({"path": str(pkg_path)}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            parsed = json.load(resp)
        clean = {k: v for k, v in parsed.items() if "base64" not in k.lower() and "icon" not in k.lower()}
        if clean.get("platform") != "ps5" or clean.get("authenticity") != "fake_debug":
            raise RuntimeError(f"PS5Upload rejected FPKG format: {clean}")
        if clean.get("title_id") != "PPSA88018" or clean.get("content_id") != "IV0000-PPSA88018_00-ECLIPSE000000000":
            raise RuntimeError(f"PS5Upload reported unexpected title identity: {clean}")
        return clean
    except (urllib.error.URLError, TimeoutError):
        return None


def build_fpkg(
    player_dir: Path,
    output_dir: Path,
    ps5_settings_dir: Path = DEFAULT_PS5_SETTINGS,
    pub_cmd: Path = DEFAULT_PUB_CMD,
    release_version: str = "1.2.2",
    apply_io_compat: bool = True,
    stage_usb_root: Path | None = None,
    allow_smoke_minimal: bool = False,
) -> dict:
    player_dir = player_dir.resolve()
    output_dir = output_dir.resolve()
    ps5_settings_dir = ps5_settings_dir.resolve()
    pub_cmd = pub_cmd.resolve()

    if not pub_cmd.is_file():
        raise FileNotFoundError(f"Missing prospero-pub-cmd.exe: {pub_cmd}")
    if not player_dir.is_dir():
        raise FileNotFoundError(f"Missing PS5 loose build folder: {player_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    pkg_path = output_dir / CANONICAL_PKG_NAME
    gp5_path = output_dir / "PPSA88018.gp5"

    # Collect all loose build files with normalized runtime paths
    mapped_files: dict[str, Path] = {}
    for src in sorted(player_dir.rglob("*")):
        if src.is_symlink():
            raise ValueError(f"Unexpected symlink inside player build: {src}")
        if not src.is_file():
            continue
        rel = src.relative_to(player_dir).as_posix()
        if rel.endswith(".metadata.json"):
            continue
        if rel.lower() == "media/modules/il2cppuserassemblies.prx":
            rel = "Media/Modules/Il2CppUserAssemblies.prx"
        mapped_files[rel] = src

    missing_mods = REQUIRED_MODULES - set(mapped_files.keys())
    if missing_mods:
        raise ValueError(f"Player folder is missing required PS5 native modules: {sorted(missing_mods)}")

    if not allow_smoke_minimal:
        meta_dat = mapped_files.get("Media/Metadata/global-metadata.dat")
        if meta_dat is None or meta_dat.read_bytes()[:4] != bytes.fromhex("af1bb1fa"):
            raise ValueError("Missing or invalid Media/Metadata/global-metadata.dat signature")

    # Authoritative param.json (applicationDrmType="standard" for FPKG) & custom icons
    param_data = json.loads((ps5_settings_dir / "param.json").read_text(encoding="utf-8-sig"))
    param_data["applicationDrmType"] = "standard"
    param_data.pop("versionFileUri", None)
    if param_data.get("titleId") != "PPSA88018" or param_data.get("contentId") != "IV0000-PPSA88018_00-ECLIPSE000000000":
        raise ValueError("param.json identity does not match PPSA88018 / IV0000-PPSA88018_00-ECLIPSE000000000")

    with tempfile.TemporaryDirectory(prefix="eclipse-fpkg-") as tmp_str:
        tmp_dir = Path(tmp_str)
        staged_param = tmp_dir / "param.json"
        staged_param.write_text(json.dumps(param_data, indent=2) + "\n", encoding="utf-8", newline="\n")
        mapped_files["sce_sys/param.json"] = staged_param

        if (ps5_settings_dir / "icon0.png").is_file():
            mapped_files["sce_sys/icon0.png"] = ps5_settings_dir / "icon0.png"
        if (ps5_settings_dir / "pic0.png").is_file():
            mapped_files["sce_sys/pic0.png"] = ps5_settings_dir / "pic0.png"

        staged_stamp = tmp_dir / "eclipse-version.txt"
        staged_stamp.write_text(release_version + "\n", encoding="utf-8", newline="\n")
        mapped_files["Media/eclipse-version.txt"] = staged_stamp

        io_compat_report = None
        if apply_io_compat:
            raw_eboot = mapped_files["eboot.bin"].read_bytes()
            patched_eboot, io_compat_report = NativeReadCompatibility.apply(raw_eboot, ordinary_files=True)
            staged_eboot = tmp_dir / "eboot.bin"
            staged_eboot.write_bytes(patched_eboot)
            mapped_files["eboot.bin"] = staged_eboot

        elf_checks = [verify_elf64_x86_64(mapped_files[m]) for m in sorted(REQUIRED_MODULES)]

        # Write deterministic GP5 XML
        file_entries = []
        for dst_rel in sorted(mapped_files.keys()):
            src_abs = mapped_files[dst_rel].resolve().as_posix()
            file_entries.append(f'    <file dst_path="{xml_escape(dst_rel)}" src_path="{xml_escape(src_abs)}"/>')

        gp5_xml = (
            '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n'
            '<psproject fmt="gp5">\n'
            "  <volume>\n"
            "    <volume_type>prospero_app</volume_type>\n"
            f'    <package passcode="{PASSCODE_ZEROS}"/>\n'
            "  </volume>\n"
            "  <files>\n"
            + "\n".join(file_entries)
            + "\n  </files>\n"
            "</psproject>\n"
        )
        gp5_path.write_text(gp5_xml, encoding="utf-8", newline="\n")

        if pkg_path.exists():
            pkg_path.unlink()

        create_proc = subprocess.run(
            [str(pub_cmd), "img_create", "--verify", str(gp5_path), str(pkg_path)],
            capture_output=True,
            text=True,
            timeout=1800,
        )
        if create_proc.returncode != 0 or not pkg_path.is_file():
            raise RuntimeError(
                f"prospero-pub-cmd img_create failed (rc={create_proc.returncode}):\n{create_proc.stdout}\n{create_proc.stderr}"
            )

        info_proc = subprocess.run(
            [str(pub_cmd), "img_info", "-v", str(pkg_path)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if info_proc.returncode != 0:
            raise RuntimeError(f"prospero-pub-cmd img_info failed:\n{info_proc.stdout}\n{info_proc.stderr}")

    pkg_sha = sha256_file(pkg_path)
    pkg_size = pkg_path.stat().st_size
    ps5upload_verdict = try_ps5upload_parse(pkg_path)

    usb_staged_paths: list[str] = []
    if stage_usb_root is not None:
        usb_root = stage_usb_root.resolve()
        if not usb_root.is_dir():
            raise FileNotFoundError(f"USB root drive/folder is not mounted: {usb_root}")
        targets = [
            usb_root / CANONICAL_PKG_NAME,
            usb_root / "etaHEN/pkgs" / CANONICAL_PKG_NAME,
        ]
        for target_pkg in targets:
            target_pkg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pkg_path, target_pkg)
            if target_pkg.stat().st_size != pkg_size or sha256_file(target_pkg) != pkg_sha:
                raise RuntimeError(f"USB FPKG copy verification failed: {target_pkg}")
            usb_staged_paths.append(str(target_pkg))

    receipt = {
        "packagedUtc": datetime.now(timezone.utc).isoformat(),
        "format": "PS5 13.60 Fake PKG (kstuff-ng / Kraken Mount compatible)",
        "packagePath": str(pkg_path),
        "gp5Path": str(gp5_path),
        "packageBytes": pkg_size,
        "packageSha256": pkg_sha,
        "titleId": "PPSA88018",
        "contentId": "IV0000-PPSA88018_00-ECLIPSE000000000",
        "releaseVersion": release_version,
        "fileCount": len(mapped_files),
        "elfChecks": elf_checks,
        "ioCompatibilityPatch": io_compat_report,
        "imgCreateOutput": (create_proc.stdout + "\n" + create_proc.stderr).strip(),
        "imgInfoSummary": info_proc.stdout.strip(),
        "ps5UploadParse": ps5upload_verdict,
        "usbStagedPaths": usb_staged_paths,
    }
    (output_dir / "fpkg-1360-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=Path, required=True, help="Path to Unity PS5 Player/Build folder")
    parser.add_argument("--output-dir", type=Path, default=PIPELINE_ROOT / "Output/FPKG-1360")
    parser.add_argument("--ps5-settings", type=Path, default=DEFAULT_PS5_SETTINGS)
    parser.add_argument("--pub-cmd", type=Path, default=DEFAULT_PUB_CMD)
    parser.add_argument("--release-version", default="1.2.2")
    parser.add_argument("--no-io-compat", action="store_true", help="Skip 14-byte APR->pread patch on eboot.bin")
    parser.add_argument("--stage-usb", type=Path, help="Stage verified .pkg to <USB>:\\ and <USB>:\\etaHEN\\pkgs\\")
    parser.add_argument("--allow-smoke-minimal", action="store_true", help="Allow minimal smoke-test layout without global-metadata.dat")
    args = parser.parse_args()

    receipt = build_fpkg(
        player_dir=args.player,
        output_dir=args.output_dir,
        ps5_settings_dir=args.ps5_settings,
        pub_cmd=args.pub_cmd,
        release_version=args.release_version,
        apply_io_compat=not args.no_io_compat,
        stage_usb_root=args.stage_usb,
        allow_smoke_minimal=args.allow_smoke_minimal,
    )
    print(json.dumps({
        "status": "ok",
        "packagePath": receipt["packagePath"],
        "packageBytes": receipt["packageBytes"],
        "packageSha256": receipt["packageSha256"],
        "ps5UploadAuthenticity": receipt["ps5UploadParse"]["authenticity"] if receipt["ps5UploadParse"] else "offline",
        "usbStagedPaths": receipt["usbStagedPaths"],
    }, indent=2))


if __name__ == "__main__":
    main()
