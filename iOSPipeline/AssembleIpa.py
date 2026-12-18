"""Combine Xcode-compiled arm64 native code with the exact hash-pinned Unity Data folder."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import shutil
import stat
import struct
import zipfile


def _maybe_thin_single_arm64_fat(raw: bytes) -> bytes:
    """Thin a 1-slice arm64 FAT Mach-O wrapper (e.g. Unity 6 UnityRuntime) to a plain arm64 Mach-O."""
    if len(raw) < 28:
        return raw
    magic, nfat = struct.unpack(">II", raw[:8])
    if magic != 0xCAFEBABE or nfat != 1:
        return raw
    cputype, _cpusub, offset, size, _align = struct.unpack(">IIIII", raw[8:28])
    if cputype != 0x0100000C or offset + size > len(raw) or size < 32:
        return raw
    sliced = raw[offset : offset + size]
    if struct.unpack("<I", sliced[:4])[0] != 0xFEEDFACF:
        return raw
    return sliced


def assemble(native_archive, data_root, manifest_path, expected_hash, destination, overwrite=False):
    native_archive = Path(native_archive)
    data_root = Path(data_root).resolve()
    destination = Path(destination)
    if destination.exists():
        if overwrite:
            destination.unlink()
        else:
            raise FileExistsError(f"Destination already exists: {destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(".ipa.partial")
    if partial.exists():
        raise FileExistsError(f"Preserve or clean interrupted partial assembly first: {partial}")

    raw = Path(manifest_path).read_bytes()
    actual_manifest_hash = hashlib.sha256(raw).hexdigest()
    assert actual_manifest_hash == expected_hash, (
        f"Data manifest SHA-256 mismatch: expected {expected_hash}, got {actual_manifest_hash}"
    )

    manifest = json.loads(raw)
    files = manifest["files"]
    seen = set()
    for entry in files:
        name = PurePosixPath(entry["path"])
        assert not name.is_absolute() and ".." not in name.parts, f"Unsafe path: {entry['path']}"
        assert "\\" not in entry["path"] and ":" not in entry["path"], f"Non-POSIX path: {entry['path']}"
        assert entry["path"] not in seen, f"Duplicate manifest entry: {entry['path']}"
        seen.add(entry["path"])
        path = data_root / entry["path"]
        assert path.resolve().is_relative_to(data_root) and not path.is_symlink(), f"Unsafe file: {path}"
        assert path.is_file() and path.stat().st_size == entry["bytes"], f"Missing or resized Data file: {path}"

    try:
        with zipfile.ZipFile(native_archive) as native:
            entries = native.infolist()
            app_names = {
                PurePosixPath(e.filename).parts[1]
                for e in entries
                if e.filename.startswith("Payload/") and len(PurePosixPath(e.filename).parts) >= 2
            }
            assert len(app_names) == 1, f"Expected 1 .app in Payload/, found {app_names}"
            app = app_names.pop()
            assert app.endswith(".app"), f"Unexpected Payload entry: {app}"
            prefix = "Payload/" + app + "/"
            assert prefix + "Data/.eclipse-ci-content-pending.txt" in native.namelist(), (
                "Native archive missing expected separate-unity-data placeholder"
            )

            stripped_signatures = 0
            thinned_frameworks = []
            with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as output:
                for entry in entries:
                    name = PurePosixPath(entry.filename)
                    assert not name.is_absolute() and ".." not in name.parts
                    assert entry.filename.startswith(prefix) and not stat.S_ISLNK(entry.external_attr >> 16)
                    if entry.filename.startswith(prefix + "Data/"):
                        assert entry.is_dir() or entry.filename == prefix + "Data/.eclipse-ci-content-pending.txt"
                        continue
                    if entry.is_dir():
                        continue
                    rel_app = entry.filename[len(prefix):]
                    # Strip stale pre-existing framework _CodeSignature/ artifacts (e.g. Unity 6 UnityRuntime)
                    # so Sideloadly, iloader, SideStore, AltStore, and TrollStore all sign cleanly.
                    if rel_app.startswith("Frameworks/") and "/_CodeSignature/" in rel_app:
                        stripped_signatures += 1
                        continue
                    if rel_app.startswith("Frameworks/") and entry.file_size <= 8 * 1024 * 1024:
                        raw_bytes = native.read(entry)
                        thinned = _maybe_thin_single_arm64_fat(raw_bytes)
                        if thinned is not raw_bytes:
                            zi = zipfile.ZipInfo(entry.filename, date_time=entry.date_time)
                            zi.compress_type = zipfile.ZIP_DEFLATED
                            zi.external_attr = entry.external_attr
                            zi.create_system = entry.create_system
                            output.writestr(zi, thinned)
                            thinned_frameworks.append(rel_app)
                            continue
                    with native.open(entry) as source, output.open(entry, "w", force_zip64=True) as target:
                        shutil.copyfileobj(source, target, 1024 * 1024)

                for entry in files:
                    digest = hashlib.sha256()
                    with (data_root / entry["path"]).open("rb") as source, output.open(
                        prefix + "Data/" + entry["path"], "w", force_zip64=True
                    ) as target:
                        while chunk := source.read(1024 * 1024):
                            digest.update(chunk)
                            target.write(chunk)
                    assert digest.hexdigest() == entry["sha256"], "Unity Data changed: " + entry["path"]

        with zipfile.ZipFile(partial) as result:
            assert result.testzip() is None, "Assembled IPA CRC check failed"
            actual = {
                name[len(prefix + "Data/"):]
                for name in result.namelist()
                if name.startswith(prefix + "Data/") and not name.endswith("/")
            }
            assert actual == seen, "Assembled IPA Data/ file set does not match manifest"

        partial.rename(destination)
    except Exception:
        if partial.exists():
            partial.unlink()
        raise

    return {
        "completeGameData": True,
        "dataFilesVerified": len(files),
        "dataBytes": sum(f["bytes"] for f in files),
        "unityDataManifestSha256": expected_hash,
        "strippedFrameworkSignatures": stripped_signatures,
        "thinnedFrameworks": thinned_frameworks,
    }
