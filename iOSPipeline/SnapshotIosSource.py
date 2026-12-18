"""Snapshot the modified and added source files used by a completed iOS Unity export."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys
import zipfile

import Config


def snapshot_source(overwrite: bool = False) -> dict:
    Config.ensure_dirs()
    receipt = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
    assert receipt.get("exported"), "Finish the Unity export before recording source overlay"

    project = Config.PROJECT_DIR
    output = Config.EVIDENCE_DIR / "ios-source-overlay.zip"
    if output.exists():
        if overwrite:
            output.unlink()
        else:
            raise FileExistsError(f"Preserve or overwrite previous source snapshot: {output}")

    scope = [
        "Assets/EclipseNative",
        "Assets/EclipseNative.meta",
        "Assets/Editor",
        "Assets/Scripts/Eclipse",
        "Assets/Shaders",
        "Assets/link.xml",
        "Packages",
        "ProjectSettings",
    ]
    existing_scope = [s for s in scope if (project / s).exists()]

    def git(*args):
        return subprocess.check_output(["git", "-C", str(project), *args])

    files = set(git("diff", "--name-only", "-z", "--", *existing_scope).decode("utf-8").split("\0"))
    files.update(git("ls-files", "--others", "--exclude-standard", "-z", "--", *existing_scope).decode("utf-8").split("\0"))
    files.discard("")

    records = []
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            path = project / name
            if not path.is_file() or path.is_symlink():
                continue
            content = path.read_bytes()
            records.append({"path": name, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()})
            archive.writestr(name, content)

        generated = project / "Assets" / "Resources" / "SF2Content" / "gameplay.bytes"
        gameplay_bytes = generated.stat().st_size if generated.is_file() else 0
        gameplay_sha = None
        if generated.is_file():
            with generated.open("rb") as stream:
                gameplay_sha = hashlib.file_digest(stream, "sha256").hexdigest()

        source_receipt = {
            "sourceCommit": receipt["sourceCommit"],
            "releaseVersion": receipt.get("releaseVersion"),
            "editor": receipt["editor"],
            "files": records,
            "gameplayBytes": gameplay_bytes,
            "gameplaySha256": gameplay_sha,
        }
        archive.writestr("ios-source-receipt.json", json.dumps(source_receipt, indent=2))

    (Config.EVIDENCE_DIR / "ios-source-receipt.json").write_text(json.dumps(source_receipt, indent=2), encoding="utf-8")
    with output.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    result = {"overlay": str(output), "sha256": digest, "files": len(records)}
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    overwrite = "--overwrite" in sys.argv
    snapshot_source(overwrite=overwrite)
