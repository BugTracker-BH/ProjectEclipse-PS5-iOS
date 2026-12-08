"""
Generate or re-sync PS5NativeProject (Unity 2022.3.5f1) from ProjectEclipse (release-1.1.3).

Features:
- Syncs Assets/, Packages/, ProjectSettings/ from ProjectEclipse into PS5Pipeline/PS5NativeProject.
- Hardlinks verified immutable StreamingAssets/SF2Content/ArtBundles/*.tar.lz4 when on the same NTFS volume
  (falls back to copy2 across volumes), saving ~2.9 GiB of C: space and syncing in seconds.
- Configures Unity 2022.3.5f1 ProjectVersion.txt, ProjectSettings.asset (bundleVersion 1.1.3, PS5 IL2CPP,
  --compiler-flags=-ffp-contract=off), and manifest.json (com.unity.inputsystem 1.10.0, newtonsoft-json 3.2.2).
- Extracts com.unity.inputsystem.ps5-1.0.2.tgz from EclipseToolchains/PS5_Unity_packages (applying #if UNITY_EDITOR
  guard around Processors.cs's unused UnityEditor import for clean standalone player builds) and embeds
  org.moonsharp.moonsharp.
- Applies idempotent Unity 6 -> Unity 2022.3 compatibility guards on Editor scripts and detaches obsolete
  disabled GI LightingDataAsset references on the 7 canonical scenes.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

PIPELINE_ROOT = Path(__file__).resolve().parent
WORKSPACE_ROOT = PIPELINE_ROOT.parent
DEFAULT_SOURCE = WORKSPACE_ROOT / "ProjectEclipse"
DEFAULT_DEST = PIPELINE_ROOT / "PS5NativeProject"
DEFAULT_TOOLCHAINS = WORKSPACE_ROOT.parent / "EclipseToolchains"
DEFAULT_PS5_INPUT_TGZ = DEFAULT_TOOLCHAINS / "PS5_Unity_packages" / "com.unity.inputsystem.ps5-1.0.2.tgz"
PRIOR_MOONSHARP_DIR = Path(
    r"C:\Users\Kinan\Documents\Codex\2026-10-18\task\Eclipse-PS5-Unity6-20261020\NativeProject\Packages\org.moonsharp.moonsharp"
)
TEMPLATES_DIR = PIPELINE_ROOT / "Templates"

# Editor scripts in ProjectEclipse that rely on Unity 6 BuildProfile / Android / iOS APIs not needed in PS5 Unity 2022
UNITY6_ONLY_EDITOR_PATTERNS = (
    "Assets/Editor/BurstPlayerPluginsFix.cs",
    "Assets/Editor/EclipsePlayerBuild.cs",
    "Assets/Editor/EclipseUnity6Workflows.cs",
    "Assets/Editor/AndroidArtStrip.cs",
    "Assets/Editor/AndroidDataSplit.cs",
    "Assets/Editor/EclipseAndroidActivity.cs",
    "Assets/Editor/EclipseAndroidAppIcon.cs",
    "Assets/Editor/EclipseAndroidUpdater.cs",
    "Assets/Editor/EclipseIosBuild.cs",
    "Assets/Editor/EclipseIosPostprocess.cs",
)


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def link_or_copy_immutable(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if dst.stat().st_size == src.stat().st_size:
            return "reused"
        dst.unlink()
    try:
        os.link(src, dst)
        return "hardlinked"
    except OSError:
        shutil.copy2(src, dst)
        return "copied"


def wrap_if_needed(text: str, guard_expr: str, else_body: str | None = None) -> tuple[str, bool]:
    stripped = text.lstrip("\ufeff")
    first_lines = "\n".join(stripped.splitlines()[:5])
    if guard_expr in first_lines:
        return text, False
    if else_body:
        return f"#if {guard_expr}\n{stripped}\n#else\n{else_body.rstrip()}\n#endif\n", True
    return f"#if {guard_expr}\n{stripped}\n#endif\n", True


ANDROID_DATA_SPLIT_FALLBACK = """using System;
using System.IO;
using System.IO.Compression;

public static class AndroidDataSplit
{
    public static void AddFixedTimeEntry(ZipArchive archive, string file, string entry)
    {
        ZipArchiveEntry zipEntry = archive.CreateEntry(entry, CompressionLevel.Optimal);
        zipEntry.LastWriteTime = new DateTimeOffset(2000, 1, 1, 0, 0, 0, TimeSpan.Zero);
        using (Stream output = zipEntry.Open())
        using (FileStream input = File.OpenRead(file))
            input.CopyTo(output);
    }
}
"""


def apply_unity2022_source_compat(project_dir: Path, changes: list[dict]) -> None:
    # 1. Guard Unity 6 / non-PS5 platform editor scripts so Unity 2022.3.5f1 compiles Assembly-CSharp-Editor cleanly
    for rel in UNITY6_ONLY_EDITOR_PATTERNS:
        target = project_dir / rel
        if not target.is_file():
            continue
        before = target.read_text(encoding="utf-8-sig")
        fallback = ANDROID_DATA_SPLIT_FALLBACK if rel == "Assets/Editor/AndroidDataSplit.cs" else None
        after, modified = wrap_if_needed(before, "UNITY_6000_0_OR_NEWER", else_body=fallback)
        if modified:
            target.write_text(after, encoding="utf-8", newline="\n")
            changes.append({"path": rel, "reason": "Guard Unity 6 / mobile editor workflow script for Unity 2022.3 PS5 project"})

    # 2. Check all Editor/*.cs for UnityEditor.Build.Profile or UnityEditor.Android or UnityEditor.iOS.Xcode imports
    editor_dir = project_dir / "Assets/Editor"
    if editor_dir.is_dir():
        for cs_path in sorted(editor_dir.rglob("*.cs")):
            rel = cs_path.relative_to(project_dir).as_posix()
            if cs_path.name.startswith("EclipsePs5"):
                continue
            txt = cs_path.read_text(encoding="utf-8-sig")
            if any(ns in txt for ns in ("UnityEditor.Build.Profile", "UnityEditor.Android", "UnityEditor.iOS", "Unity.Multiplayer.Playmode")):
                after, modified = wrap_if_needed(txt, "UNITY_6000_0_OR_NEWER")
                if modified:
                    cs_path.write_text(after, encoding="utf-8", newline="\n")
                    changes.append({"path": rel, "reason": "Guard Unity 6 / mobile-only Editor namespace import"})

    # 3. Check Runtime/Scripts for Unity 6-only APIs if not yet guarded in ProjectEclipse
    epmc = project_dir / "Assets/Scripts/Eclipse/Runtime/EditorPlayModeContext.cs"
    if epmc.is_file():
        txt = epmc.read_text(encoding="utf-8-sig")
        if "CurrentPlayer" in txt and "#if UNITY_EDITOR && UNITY_6000_0_OR_NEWER" not in txt:
            updated = txt.replace("#if UNITY_EDITOR\n", "#if UNITY_EDITOR && UNITY_6000_0_OR_NEWER\n", 1)
            updated = updated.replace("#if UNITY_EDITOR\r\n", "#if UNITY_EDITOR && UNITY_6000_0_OR_NEWER\r\n", 1)
            if updated != txt:
                epmc.write_text(updated, encoding="utf-8", newline="\n")
                changes.append({"path": "Assets/Scripts/Eclipse/Runtime/EditorPlayModeContext.cs", "reason": "Guard Unity 6 CurrentPlayer API"})

    # 4. GraphicsStateCollection (Unity 6 only)
    for cs_path in sorted((project_dir / "Assets/Scripts").rglob("*.cs")):
        txt = cs_path.read_text(encoding="utf-8-sig")
        rel = cs_path.relative_to(project_dir).as_posix()
        modified = False

        if "GraphicsStateCollection" in txt and "UNITY_6000_0_OR_NEWER" not in txt:
            txt, mod = wrap_if_needed(txt, "UNITY_6000_0_OR_NEWER")
            modified = modified or mod

        # Guard Unity.Burst in Unity 2022 PS5 project (jobs run natively in C++ via IL2CPP IJobParallelFor)
        if "using Unity.Burst;" in txt and "#if UNITY_6000_0_OR_NEWER\nusing Unity.Burst;" not in txt:
            txt = txt.replace("using Unity.Burst;", "#if UNITY_6000_0_OR_NEWER\nusing Unity.Burst;\n#endif")
            txt = re.sub(
                r"^(\s*)\[BurstCompile([^\]]*)\]",
                r"#if UNITY_6000_0_OR_NEWER\n\1[BurstCompile\2]\n#endif",
                txt,
                flags=re.M,
            )
            modified = True

        # Single-arg Object.FindObjectsByType<T>() without FindObjectsSortMode was added in Unity 6;
        # Unity 2022.3 requires FindObjectsByType<T>(FindObjectsSortMode.None).
        new_txt = re.sub(
            r"(\bFindObjectsByType\s*<[^>]+>\s*)\(\s*\)",
            r"\1(UnityEngine.FindObjectsSortMode.None)",
            txt,
        )
        if new_txt != txt:
            txt = new_txt
            modified = True

        # Awaitable / TextGeneratorType or other Unity 6isms handled if needed
        if modified:
            cs_path.write_text(txt, encoding="utf-8", newline="\n")
            changes.append({"path": rel, "reason": "Unity 2022.3 API compatibility adjustment"})


def extract_ps5_input_package(tgz_path: Path, dest_pkg_dir: Path) -> dict:
    if not tgz_path.is_file():
        raise FileNotFoundError(f"Missing com.unity.inputsystem.ps5 tarball: {tgz_path}")
    if dest_pkg_dir.exists():
        shutil.rmtree(dest_pkg_dir)
    dest_pkg_dir.mkdir(parents=True, exist_ok=True)

    with tarfile.open(tgz_path, "r:gz") as archive:
        for member in archive.getmembers():
            if not member.name.startswith("package/"):
                continue
            rel = member.name[len("package/"):]
            if not rel or ".." in Path(rel).parts:
                continue
            target = dest_pkg_dir / rel
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = archive.extractfile(member)
                if extracted is not None:
                    target.write_bytes(extracted.read())

    # Fix unguarded `using UnityEditor;` in Processors.cs so non-Editor player compilation succeeds cleanly
    processors_cs = dest_pkg_dir / "InputSystem/Processors/Processors.cs"
    if processors_cs.is_file():
        proc_txt = processors_cs.read_text(encoding="utf-8-sig")
        if "\nusing UnityEditor;" in proc_txt and "#if UNITY_EDITOR\nusing UnityEditor;" not in proc_txt:
            proc_txt = proc_txt.replace("using UnityEditor;", "#if UNITY_EDITOR\nusing UnityEditor;\n#endif", 1)
            processors_cs.write_text(proc_txt, encoding="utf-8", newline="\n")

    pkg_json = json.loads((dest_pkg_dir / "package.json").read_text(encoding="utf-8-sig"))
    if pkg_json.get("name") != "com.unity.inputsystem.ps5" or pkg_json.get("version") != "1.0.2":
        raise RuntimeError(f"Unexpected PS5 input package metadata: {pkg_json.get('name')}@{pkg_json.get('version')}")
    return {
        "name": pkg_json["name"],
        "version": pkg_json["version"],
        "sourceTgz": str(tgz_path),
        "sourceSha256": sha256_file(tgz_path),
    }


def generate(
    source: Path,
    destination: Path,
    ps5_input_tgz: Path,
    release_version: str = "1.2.2",
    clean: bool = False,
    verify_art_hashes: bool = True,
) -> dict:
    source = source.resolve()
    destination = destination.resolve()
    ps5_input_tgz = ps5_input_tgz.resolve()

    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError("Destination PS5NativeProject must be outside ProjectEclipse source checkout.")

    if clean and destination.exists():
        shutil.rmtree(destination)

    head_commit = "unknown"
    head_branch = "unknown"
    try:
        head_commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
        head_branch = subprocess.check_output(["git", "-C", str(source), "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip()
    except Exception:
        pass

    # Verify all art archives declared in catalog.json (13 .tar bundles in release-1.1.3, 94 .tar.lz4 in 1.0.x)
    catalog_path = source / "Assets/Resources/SF2Content/Art/catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
    expected_bundles = [item for item in catalog.get("bundles", []) if item.get("file")]
    verified_art = []
    for item in expected_bundles:
        fname = item["file"]
        art_file = source / "Assets/StreamingAssets/SF2Content/ArtBundles" / fname
        if not art_file.is_file() or art_file.stat().st_size != item["size"]:
            actual_size = art_file.stat().st_size if art_file.is_file() else None
            raise RuntimeError(f"Missing or size-mismatched art archive: {fname} (expected {item['size']}, actual {actual_size})")
        if verify_art_hashes and sha256_file(art_file) != item["sha256"]:
            raise RuntimeError(f"SHA-256 mismatch on art archive: {fname}")
        verified_art.append(fname)
    if not verified_art:
        raise RuntimeError("No art archives found in catalog.json")

    destination.mkdir(parents=True, exist_ok=True)

    # Incremental sync of Assets/ and ProjectSettings/ (only copy new/modified files, prune deleted files)
    copied_count = 0
    reused_count = 0
    hardlinked_count = 0

    for folder_name in ("Assets", "ProjectSettings"):
        src_root = source / folder_name
        dst_root = destination / folder_name
        expected_rel_files: set[Path] = set()

        for dirpath, _dirnames, filenames in os.walk(src_root, followlinks=False):
            dp = Path(dirpath)
            rel_dir = dp.relative_to(source)
            (destination / rel_dir).mkdir(parents=True, exist_ok=True)
            is_immutable_stream = "StreamingAssets" in rel_dir.parts and (
                "ArtBundles" in rel_dir.parts or "Videos" in rel_dir.parts or "Music" in rel_dir.parts
            )
            for fname in filenames:
                sfile = dp / fname
                if sfile.is_symlink():
                    raise RuntimeError(f"Unexpected symlink in source: {sfile}")
                rel_file = rel_dir / fname
                expected_rel_files.add(rel_file)
                dfile = destination / rel_file
                if is_immutable_stream and not fname.endswith(".meta") and sfile.stat().st_size > 65536:
                    mode = link_or_copy_immutable(sfile, dfile)
                    if mode == "hardlinked":
                        hardlinked_count += 1
                    elif mode == "reused":
                        reused_count += 1
                    else:
                        copied_count += 1
                else:
                    s_stat = sfile.stat()
                    if dfile.is_file():
                        d_stat = dfile.stat()
                        # Always refresh files touched by apply_unity2022_source_compat or .unity scenes, else fast-skip identical size+mtime
                        is_mutated_type = fname.endswith((".cs", ".unity", ".asset", ".txt")) and folder_name == "ProjectSettings"
                        if not is_mutated_type and not fname.endswith(".unity") and rel_dir != Path("Assets/Editor"):
                            if d_stat.st_size == s_stat.st_size and abs(d_stat.st_mtime_ns - s_stat.st_mtime_ns) < 2_000_000_000:
                                reused_count += 1
                                continue
                    shutil.copy2(sfile, dfile)
                    copied_count += 1

        # Prune any stale files in destination folder that no longer exist in source
        if dst_root.is_dir():
            for dirpath, _dirnames, filenames in os.walk(dst_root, topdown=False):
                dp = Path(dirpath)
                for fname in filenames:
                    dfile = dp / fname
                    if dfile.relative_to(destination) not in expected_rel_files:
                        dfile.unlink()

    packages_dir = destination / "Packages"
    if packages_dir.exists():
        shutil.rmtree(packages_dir)
    packages_dir.mkdir(parents=True, exist_ok=True)

    if (source / "AGENTS.md").is_file():
        shutil.copy2(source / "AGENTS.md", destination / "AGENTS.md")

    # Copy BuildScripts/bundled-mods.txt + Mods/ and link sibling DefinitiveEdition128 so BundledModsBuildProcessor packs de128 + chiaroscuro2
    bundled_mods_txt = source / "BuildScripts/bundled-mods.txt"
    if bundled_mods_txt.is_file():
        (destination / "BuildScripts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(bundled_mods_txt, destination / "BuildScripts/bundled-mods.txt")
    src_mods = source / "Mods"
    if src_mods.is_dir():
        dst_mods = destination / "Mods"
        if dst_mods.exists():
            shutil.rmtree(dst_mods)
        shutil.copytree(src_mods, dst_mods)
    src_de128 = source.parent / "DefinitiveEdition128"
    dst_de128 = destination.parent / "DefinitiveEdition128"
    if src_de128.is_dir() and not dst_de128.exists():
        subprocess.run(
            ["cmd.exe", "/c", "mklink", "/J", str(dst_de128), str(src_de128)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    compatibility_changes: list[dict] = []

    # Configure Packages/manifest.json + embedded packages
    manifest_template = json.loads((TEMPLATES_DIR / "manifest-2022.json").read_text(encoding="utf-8-sig"))
    embedded_packages = []

    # Copy any embedded local packages from ProjectEclipse/Packages/* (e.g. fidelityfx.fsr in release-1.1.3)
    src_packages_dir = source / "Packages"
    if src_packages_dir.is_dir():
        for child in sorted(src_packages_dir.iterdir()):
            if child.is_dir() and (child / "package.json").is_file() and not (packages_dir / child.name).exists():
                shutil.copytree(child, packages_dir / child.name)
                pkg_meta = json.loads((child / "package.json").read_text(encoding="utf-8-sig"))
                embedded_packages.append({
                    "name": pkg_meta.get("name", child.name),
                    "version": pkg_meta.get("version", "local"),
                    "sourceDir": str(child),
                })

    ps5_pkg_info = extract_ps5_input_package(ps5_input_tgz, packages_dir / "com.unity.inputsystem.ps5")
    embedded_packages.append(ps5_pkg_info)

    if PRIOR_MOONSHARP_DIR.is_dir() and (PRIOR_MOONSHARP_DIR / "package.json").is_file():
        shutil.copytree(PRIOR_MOONSHARP_DIR, packages_dir / "org.moonsharp.moonsharp")
        manifest_template["dependencies"].pop("org.moonsharp.moonsharp", None)
        embedded_packages.append({
            "name": "org.moonsharp.moonsharp",
            "sourceDir": str(PRIOR_MOONSHARP_DIR),
        })
    else:
        src_manifest = json.loads((source / "Packages/manifest.json").read_text(encoding="utf-8-sig"))
        manifest_template["dependencies"]["org.moonsharp.moonsharp"] = src_manifest["dependencies"]["org.moonsharp.moonsharp"]

    (packages_dir / "manifest.json").write_text(json.dumps(manifest_template, indent=2) + "\n", encoding="utf-8", newline="\n")
    compatibility_changes.append({"path": "Packages/manifest.json", "reason": "Unity 2022.3.5f1 package set with InputSystem 1.10.0 and embedded PS5 1.0.2 + MoonSharp"})

    # Configure ProjectVersion.txt
    (destination / "ProjectSettings/ProjectVersion.txt").write_text(
        "m_EditorVersion: 2022.3.5f1\nm_EditorVersionWithRevision: 2022.3.5f1 (9674261d40ee)\n",
        encoding="utf-8",
        newline="\n",
    )
    compatibility_changes.append({"path": "ProjectSettings/ProjectVersion.txt", "reason": "Target Unity 2022.3.5f1 (9674261d40ee)"})

    # Configure ProjectSettings.asset from proven 2022 template, stamped to release_version
    proj_settings_txt = (TEMPLATES_DIR / "ProjectSettings-2022.txt").read_text(encoding="utf-8-sig")
    proj_settings_txt = re.sub(
        r"^(\s*bundleVersion:\s*).*$",
        rf"\g<1>{release_version}",
        proj_settings_txt,
        count=1,
        flags=re.M,
    )
    (destination / "ProjectSettings/ProjectSettings.asset").write_text(proj_settings_txt, encoding="utf-8", newline="\n")

    # Copy prebuilt x86_64-sie-ps5 static libraries (BasisU 2.50 + Luau 0.749) into PS5NativeProject/Assets/Plugins/PS5
    native_libs_dir = PIPELINE_ROOT / "NativeLibs"
    ps5_plugins_dir = destination / "Assets/Plugins/PS5"
    if native_libs_dir.is_dir():
        ps5_plugins_dir.mkdir(parents=True, exist_ok=True)
        for lib_name in ("libeclipse_basisu.a", "libeclipse_luau.a"):
            src_lib = native_libs_dir / lib_name
            if src_lib.is_file():
                dst_lib = ps5_plugins_dir / lib_name
                if not dst_lib.is_file() or dst_lib.stat().st_size != src_lib.stat().st_size:
                    shutil.copy2(src_lib, dst_lib)
    compatibility_changes.append({"path": "ProjectSettings/ProjectSettings.asset", "reason": f"Unity 2022 PS5 IL2CPP settings stamped with bundleVersion {release_version}"})

    # Detach disabled GI lighting metadata in canonical scenes
    build_settings_txt = (destination / "ProjectSettings/EditorBuildSettings.asset").read_text(encoding="utf-8-sig")
    scenes = re.findall(r"^\s*path:\s*(Assets/.*\.unity)\s*$", build_settings_txt, re.M)
    if len(scenes) != 7:
        raise RuntimeError(f"Expected 7 canonical scenes in EditorBuildSettings.asset, found {len(scenes)}: {scenes}")

    detached_scenes = []
    for scene_rel in scenes:
        scene_path = destination / scene_rel
        scene_txt = scene_path.read_text(encoding="utf-8-sig")
        for gi_key in ("m_EnableBakedLightmaps", "m_EnableRealtimeLightmaps"):
            vals = set(re.findall(rf"^\s+{gi_key}:\s*(\d+)\s*$", scene_txt, re.M))
            if vals and vals != {"0"}:
                raise RuntimeError(f"Refusing to detach LightingDataAsset while {gi_key}={vals} in {scene_rel}")
        fixed_txt, count = re.subn(
            r"^  m_LightingDataAsset: \{fileID: 112000000, guid: [a-f0-9]{32},\s*type: 2\}$",
            "  m_LightingDataAsset: {fileID: 0}",
            scene_txt,
            flags=re.M,
        )
        if count > 0:
            scene_path.write_text(fixed_txt, encoding="utf-8", newline="\n")
            detached_scenes.append(scene_rel)

    # Apply C# Unity 6 -> Unity 2022 compatibility guards
    apply_unity2022_source_compat(destination, compatibility_changes)

    receipt = {
        "generatedUtc": datetime.now(timezone.utc).isoformat(),
        "sourceProject": str(source),
        "sourceBranch": head_branch,
        "sourceCommit": head_commit,
        "destinationProject": str(destination),
        "targetEditor": "2022.3.5f1 (9674261d40ee)",
        "releaseVersion": release_version,
        "titleId": "PPSA88018",
        "contentId": "IV0000-PPSA88018_00-ECLIPSE000000000",
        "copiedFiles": copied_count,
        "hardlinkedImmutableFiles": hardlinked_count,
        "verifiedArtArchives": len(verified_art),
        "canonicalScenes": scenes,
        "detachedLightingScenes": detached_scenes,
        "embeddedPackages": embedded_packages,
        "compatibilityChanges": compatibility_changes,
    }
    (destination / "ps5-preparation.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    evidence_dir = PIPELINE_ROOT / "Evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / "ps5-native-preparation.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--destination", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--ps5-input-tgz", type=Path, default=DEFAULT_PS5_INPUT_TGZ)
    parser.add_argument("--release-version", default="1.2.2")
    parser.add_argument("--clean", action="store_true", help="Delete destination completely before generating")
    parser.add_argument("--skip-art-sha", action="store_true", help="Verify art sizes only for fast iterative re-sync")
    args = parser.parse_args()

    result = generate(
        source=args.source,
        destination=args.destination,
        ps5_input_tgz=args.ps5_input_tgz,
        release_version=args.release_version,
        clean=args.clean,
        verify_art_hashes=not args.skip_art_sha,
    )
    print(json.dumps({
        "status": "ok",
        "destination": result["destinationProject"],
        "sourceBranch": result["sourceBranch"],
        "sourceCommit": result["sourceCommit"],
        "copiedFiles": result["copiedFiles"],
        "hardlinkedImmutableFiles": result["hardlinkedImmutableFiles"],
        "verifiedArtArchives": result["verifiedArtArchives"],
        "compatibilityChanges": len(result["compatibilityChanges"]),
    }, indent=2))


if __name__ == "__main__":
    main()
