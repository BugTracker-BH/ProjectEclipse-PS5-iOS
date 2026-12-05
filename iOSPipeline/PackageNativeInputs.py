"""Keep multi-GB Unity Data local; package & chunk native Xcode inputs for <private-ios-ci-repo>."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import sys
import zipfile

import Config

MAX_PARTS = 32
DEFAULT_CHUNK_BYTES = 16 * 1024 * 1024
PLACEHOLDER_TEXT = b"Unity Data is restored from the hash-pinned local export before IPA delivery.\n"


def package_native_inputs(
    xcode_dir: Path,
    destination: Path,
    source_commit: str,
    editor: str,
    overlay_zip: Path,
    overlay_receipt: Path,
    chunk_bytes: int = DEFAULT_CHUNK_BYTES,
) -> dict:
    xcode_dir = Path(xcode_dir).resolve()
    destination = Path(destination).resolve()
    assert (xcode_dir / "Unity-iPhone.xcodeproj" / "project.pbxproj").is_file(), f"Not an Xcode export: {xcode_dir}"
    assert (xcode_dir / "Data").is_dir(), f"Missing Data/ directory in export: {xcode_dir}"
    assert not destination.exists(), f"Destination already exists: {destination}"
    destination.mkdir(parents=True)

    # 1. Hash every local Unity Data file
    data_files = []
    for path in sorted((xcode_dir / "Data").rglob("*")):
        assert not path.is_symlink(), f"Unexpected symlink in Data/: {path}"
        if path.is_file():
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            data_files.append(
                {
                    "path": path.relative_to(xcode_dir / "Data").as_posix(),
                    "bytes": path.stat().st_size,
                    "sha256": digest,
                }
            )
    data_raw = json.dumps({"sourceCommit": source_commit, "files": data_files}, indent=2).encode("utf-8")
    (destination / "unity-data-manifest.json").write_bytes(data_raw)

    # 2. Pack everything except Data/ into a temporary xcode.zip (in destination, deleted after chunking)
    archive_path = destination / "xcode.zip"
    uncompressed_total = len(PLACEHOLDER_TEXT)
    with zipfile.ZipFile(archive_path, "x", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as zf:
        for path in sorted(xcode_dir.rglob("*")):
            rel = path.relative_to(xcode_dir)
            if rel.parts[0] == "Data":
                continue
            assert not path.is_symlink(), f"Unexpected symlink in Xcode export: {path}"
            if path.is_file():
                uncompressed_total += path.stat().st_size
                zf.write(path, rel.as_posix())
        zf.writestr("Data/.eclipse-ci-content-pending.txt", PLACEHOLDER_TEXT)

    with archive_path.open("rb") as stream:
        archive_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    archive_size = archive_path.stat().st_size
    assert archive_size < 1900 * 1024 * 1024, f"Native xcode.zip unexpectedly huge ({archive_size} bytes)"

    # 3. Split into <= MAX_PARTS chunks (compatible with CI/scripts/unpack_input.py)
    effective_chunk = max(chunk_bytes, (archive_size + MAX_PARTS - 1) // MAX_PARTS)
    parts = []
    recheck = hashlib.sha256()
    with archive_path.open("rb") as stream:
        while chunk := stream.read(effective_chunk):
            part_name = f"xcode.zip.part{len(parts) + 1:03d}"
            (destination / part_name).write_bytes(chunk)
            recheck.update(chunk)
            parts.append(
                {
                    "name": part_name,
                    "bytes": len(chunk),
                    "sha256": hashlib.sha256(chunk).hexdigest(),
                }
            )
    assert recheck.hexdigest() == archive_sha256 and 1 <= len(parts) <= MAX_PARTS
    archive_path.unlink()

    with overlay_zip.open("rb") as stream:
        overlay_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    shutil.copy2(overlay_zip, destination / "ios-source-overlay.zip")
    shutil.copy2(overlay_receipt, destination / "ios-source-receipt.json")

    manifest = {
        "format": 1,
        "sourceCommit": source_commit,
        "editor": editor,
        "sourceOverlaySha256": overlay_hash,
        "contentMode": "separate-unity-data",
        "unityDataManifestSha256": hashlib.sha256(data_raw).hexdigest(),
        "uncompressedBytes": uncompressed_total,
        "archiveSha256": archive_sha256,
        "parts": parts,
    }
    raw_manifest = json.dumps(manifest, indent=2).encode("utf-8")
    (destination / "input-manifest.json").write_bytes(raw_manifest)
    manifest_sha256 = hashlib.sha256(raw_manifest).hexdigest()

    summary = {
        "directory": str(destination),
        "manifestSha256": manifest_sha256,
        "parts": len(parts),
        "chunkBytes": effective_chunk,
        "nativeInputBytes": archive_size,
        "uncompressedNativeBytes": uncompressed_total,
        "localDataFiles": len(data_files),
        "localDataBytes": sum(f["bytes"] for f in data_files),
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description="Package & chunk native iOS Xcode inputs for macOS CI")
    parser.add_argument("--suffix", default="001", help="Input package suffix")
    args = parser.parse_args()

    Config.ensure_dirs()
    receipt = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
    assert receipt.get("exported"), "Export must complete before packaging native inputs"

    short_sha = receipt["sourceCommit"][:8]
    version = receipt.get("releaseVersion") or Config.RELEASE_VERSION
    # Store chunked monolithic archives on F: (each chunk is ~16 MiB, zero cluster waste)
    dest_root = Config.F_ARTIFACTS_ROOT / "Inputs"
    dest_root.mkdir(parents=True, exist_ok=True)
    destination = dest_root / f"PrivateNativeInput-{version}-{short_sha}-{args.suffix}"

    summary = package_native_inputs(
        xcode_dir=Path(receipt["xcodeOutput"]),
        destination=destination,
        source_commit=receipt["sourceCommit"],
        editor=receipt["editor"],
        overlay_zip=Config.EVIDENCE_DIR / "ios-source-overlay.zip",
        overlay_receipt=Config.EVIDENCE_DIR / "ios-source-receipt.json",
    )
    (Config.EVIDENCE_DIR / "native-input-package.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
