"""
Independent Roslyn C# Managed Compilation Verifier for Project Eclipse (UNITY_PS5 & UNITY_STANDALONE).

Compiles every runtime, plugin, and package C# assembly from source using .NET 10 Roslyn (csc.dll)
against exact UnityEngine.Modules (2022.3.5 for PS5, 6000.6.6 for Standalone) + cached Unity packages:
  1. PS5_PLAYER_2022    (PS5NativeProject: UNITY_PS5;PLATFORM_PS5;ENABLE_IL2CPP — NO UNITY_EDITOR)
  2. PS5_STANDALONE_2022(PS5NativeProject: UNITY_STANDALONE_WIN;UNITY_STANDALONE;ENABLE_IL2CPP)
  3. STANDALONE_6000    (ProjectEclipse:   UNITY_STANDALONE_WIN;UNITY_STANDALONE;UNITY_6000_0_OR_NEWER)
  4. PS5_BUILD_SCRIPT   (EclipsePs5Build.cs verified under both Unity 2022.3.5 and Unity 6000.6.6)

Also automatically executes official Unity 2022.3.5f1 batchmode validation (-executeMethod EclipsePs5Build.ValidateProjectOnly)
whenever EclipseToolchains/Unity2022/Editor/Unity.exe is installed on disk!
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

PIPELINE_ROOT = Path(__file__).resolve().parent
WORKSPACE_ROOT = PIPELINE_ROOT.parent
TOOLCHAINS_ROOT = WORKSPACE_ROOT.parent / "EclipseToolchains"
MANAGED_REFS = TOOLCHAINS_ROOT / "ManagedRefs"
NUGET_UNITY = MANAGED_REFS / "NuGetUnity"
PRIOR_NATIVE_LIB = Path(os.environ["ECLIPSE_PRIOR_NATIVE_LIB"]) if os.environ.get("ECLIPSE_PRIOR_NATIVE_LIB") else Path("__unset_native_lib__")
PRIOR_IOS_SCRIPT_ASSEMBLIES = Path(os.environ["ECLIPSE_PRIOR_SCRIPT_ASSEMBLIES"]) if os.environ.get("ECLIPSE_PRIOR_SCRIPT_ASSEMBLIES") else Path("__unset_script_assemblies__")
REF_SHIMS_DIR = PIPELINE_ROOT / "RefShims"


def find_dotnet_and_csc() -> tuple[Path, Path, Path]:
    dotnet_exe = Path(r"C:\Program Files\dotnet\dotnet.exe")
    if not dotnet_exe.is_file():
        raise FileNotFoundError("dotnet.exe not found at C:\\Program Files\\dotnet\\dotnet.exe")
    sdks_out = subprocess.check_output([str(dotnet_exe), "--list-sdks"], text=True)
    sdk_versions = [line.split()[0] for line in sdks_out.splitlines() if line.strip()]
    if not sdk_versions:
        raise RuntimeError("No .NET SDKs installed")
    chosen_sdk = sorted(sdk_versions, key=lambda s: [int(x) if x.isdigit() else 0 for x in s.replace("-", ".").split(".")])[-1]
    csc_dll = Path(r"C:\Program Files\dotnet\sdk") / chosen_sdk / "Roslyn/bincore/csc.dll"
    netstandard_dir = Path(r"C:\Program Files\dotnet\packs\NETStandard.Library.Ref\2.1.0\ref\netstandard2.1")
    if not csc_dll.is_file():
        raise FileNotFoundError(f"Missing Roslyn csc.dll: {csc_dll}")
    if not (netstandard_dir / "netstandard.dll").is_file():
        raise FileNotFoundError(f"Missing netstandard2.1 ref pack: {netstandard_dir}")
    return dotnet_exe, csc_dll, netstandard_dir


UNITY_2022_COMMON_DEFINES = [
    "UNITY_5_3_OR_NEWER", "UNITY_5_4_OR_NEWER", "UNITY_5_5_OR_NEWER", "UNITY_5_6_OR_NEWER",
    "UNITY_2017_1_OR_NEWER", "UNITY_2017_2_OR_NEWER", "UNITY_2017_3_OR_NEWER", "UNITY_2017_4_OR_NEWER",
    "UNITY_2018_1_OR_NEWER", "UNITY_2018_2_OR_NEWER", "UNITY_2018_3_OR_NEWER", "UNITY_2018_4_OR_NEWER",
    "UNITY_2019_1_OR_NEWER", "UNITY_2019_2_OR_NEWER", "UNITY_2019_3_OR_NEWER", "UNITY_2019_4_OR_NEWER",
    "UNITY_2020_1_OR_NEWER", "UNITY_2020_2_OR_NEWER", "UNITY_2020_3_OR_NEWER",
    "UNITY_2021_1_OR_NEWER", "UNITY_2021_2_OR_NEWER", "UNITY_2021_3_OR_NEWER",
    "UNITY_2022_1_OR_NEWER", "UNITY_2022_2_OR_NEWER", "UNITY_2022_3_OR_NEWER",
    "UNITY_2022_3_5", "UNITY_2022_3", "UNITY_2022",
    "PLATFORM_ARCH_64", "UNITY_64", "ENABLE_IL2CPP", "NET_STANDARD_2_1", "NET_UNITY_4_8",
    "ENABLE_AUDIO", "ENABLE_CACHING", "ENABLE_CLOTH", "ENABLE_MULTIPLE_DISPLAYS", "ENABLE_PHYSICS",
    "ENABLE_TEXTURE_STREAMING", "ENABLE_LZMA", "ENABLE_UNITYEVENTS", "ENABLE_UNITYWEBREQUEST",
    "ENABLE_WWW", "ENABLE_VIDEO", "ENABLE_DIRECTOR", "ENABLE_SPRITES", "ENABLE_TERRAIN",
    "ENABLE_TILEMAP", "ENABLE_TIMELINE", "ENABLE_INPUT_SYSTEM", "ENABLE_LEGACY_INPUT_MANAGER",
    "TEXTCORE_1_0_OR_NEWER", "TEXTCORE_FONT_ENGINE_1_5_OR_NEWER",
    "CSHARP_7_OR_LATER", "CSHARP_7_3_OR_NEWER",
]

UNITY_6000_EXTRA_DEFINES = [
    "UNITY_2023_1_OR_NEWER", "UNITY_2023_2_OR_NEWER", "UNITY_2023_3_OR_NEWER",
    "UNITY_6000_0_OR_NEWER", "UNITY_6000_1_OR_NEWER", "UNITY_6000_2_OR_NEWER",
    "UNITY_6000_3_OR_NEWER", "UNITY_6000_4_OR_NEWER", "UNITY_6000_5_OR_NEWER",
    "UNITY_6000_6_OR_NEWER", "UNITY_6000_6_6", "UNITY_6000_6", "UNITY_6000",
]


def run_csc(
    dotnet_exe: Path,
    csc_dll: Path,
    out_dll: Path,
    sources: list[Path],
    references: list[Path],
    defines: list[str],
    allow_unsafe: bool = True,
    langversion: str = "9.0",
) -> dict:
    out_dll.parent.mkdir(parents=True, exist_ok=True)
    rsp_path = out_dll.with_suffix(".rsp")
    log_path = out_dll.with_suffix(".log")

    # Deduplicate references by filename (keeping first match in priority order)
    seen_names: set[str] = set()
    dedup_refs: list[Path] = []
    for ref in references:
        key = ref.name.lower()
        if key not in seen_names and ref.is_file():
            seen_names.add(key)
            dedup_refs.append(ref)

    args = [
        "-nologo",
        "-target:library",
        "-nostdlib+",
        "-deterministic+",
        f"-langversion:{langversion}",
        "-nowarn:0169,0414,0649,0618,0612,0108,0114,0219,0436,1701,1702,8032",
        f"-out:{out_dll}",
    ]
    if allow_unsafe:
        args.append("-unsafe+")
    if defines:
        args.append("-define:" + ";".join(dict.fromkeys(defines)))
    for ref in dedup_refs:
        args.append(f"-reference:{ref}")
    for src in sorted(sources):
        args.append(str(src))

    rsp_path.write_text("\n".join(f'"{a}"' for a in args) + "\n", encoding="utf-8")
    proc = subprocess.run([str(dotnet_exe), str(csc_dll), f"@{rsp_path}"], capture_output=True, text=True)
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    log_path.write_text(combined + ("\n" if combined else ""), encoding="utf-8")

    errors = [line for line in combined.splitlines() if ": error " in line]
    warnings = [line for line in combined.splitlines() if ": warning " in line]
    return {
        "assembly": out_dll.name,
        "exitCode": proc.returncode,
        "sourceCount": len(sources),
        "referenceCount": len(dedup_refs),
        "errorCount": len(errors),
        "warningCount": len(warnings),
        "errors": errors[:30],
        "outputDll": str(out_dll),
        "sha256": hashlib.sha256(out_dll.read_bytes()).hexdigest() if out_dll.is_file() else None,
    }


def collect_bcl_refs(netstandard_dir: Path) -> list[Path]:
    # Include all facade & netstandard2.1 reference DLLs so System.*, mscorlib, Microsoft.Win32.*, etc. resolve cleanly
    return sorted(netstandard_dir.glob("*.dll"))


def ensure_unpublicized_nuget_refs(unity_ver: str) -> Path:
    ver_tag = "2022.3.5" if unity_ver.startswith("2022") else "6000.6.6"
    raw_dir = NUGET_UNITY / ver_tag / "lib/netstandard2.0"
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"Missing NuGetUnity directory: {raw_dir}")
    unpub_dir = PIPELINE_ROOT / "BuildChecks/UnpublicizedUnity" / ver_tag
    if not (unpub_dir / "UnityEngine.CoreModule.dll").is_file():
        unpub_proj = REF_SHIMS_DIR / "UnpublicizeRefs/UnpublicizeRefs.csproj"
        dotnet_exe = Path(r"C:\Program Files\dotnet\dotnet.exe")
        subprocess.run(
            [str(dotnet_exe), "run", "--project", str(unpub_proj), "--", str(raw_dir), str(unpub_dir)],
            check=True,
        )
    return unpub_dir


def collect_engine_refs(unity_ver: str) -> list[Path]:
    # Prefer real installed Unity Editor Managed DLLs if present
    if unity_ver.startswith("2022"):
        real_editor = TOOLCHAINS_ROOT / "Unity2022/Editor/Data/Managed/UnityEngine"
        ui_cache = PRIOR_NATIVE_LIB / "ScriptAssemblies"
    else:
        real_editor = TOOLCHAINS_ROOT / "Unity6/Editor/Data/Managed/UnityEngine"
        hub_editor = Path(r"C:\Program Files\Unity\Hub\Editor\6000.6.6f1\Editor\Data\Managed\UnityEngine")
        if hub_editor.is_dir():
            real_editor = hub_editor
        ui_cache = PRIOR_IOS_SCRIPT_ASSEMBLIES if PRIOR_IOS_SCRIPT_ASSEMBLIES.is_dir() else (PRIOR_NATIVE_LIB / "ScriptAssemblies")

    refs: list[Path] = []
    if real_editor.is_dir():
        refs.extend(sorted(real_editor.glob("*.dll")))
    else:
        unpub_dir = ensure_unpublicized_nuget_refs(unity_ver)
        refs.extend(sorted(unpub_dir.glob("*.dll")))

    # Add UI / TMP / Timeline / InputSystem package DLLs
    pkg_dll_names = [
        "UnityEngine.UI.dll",
        "Unity.TextMeshPro.dll",
        "Unity.Timeline.dll",
        "Unity.InputSystem.dll",
        "Unity.InputSystem.ForUI.dll",
        "UnityEngine.TestRunner.dll",
    ]
    for dll_name in pkg_dll_names:
        cand = ui_cache / dll_name
        if cand.is_file():
            refs.append(cand)
        elif (MANAGED_REFS / dll_name).is_file():
            refs.append(MANAGED_REFS / dll_name)
        elif (PRIOR_IOS_SCRIPT_ASSEMBLIES / dll_name).is_file():
            refs.append(PRIOR_IOS_SCRIPT_ASSEMBLIES / dll_name)

    newtonsoft = PRIOR_NATIVE_LIB / "PackageCache/com.unity.nuget.newtonsoft-json@3.2.2/Runtime/Newtonsoft.Json.dll"
    if newtonsoft.is_file():
        refs.append(newtonsoft)

    return refs


def collect_project_sources(project_dir: Path) -> dict[str, list[Path]]:
    assets = project_dir / "Assets"
    updates_root = assets / "Scripts/Eclipse/Updates/Core"
    runtime_root = assets / "Scripts/Eclipse/Runtime"
    plugins_root = assets / "Plugins"

    updates_cs: list[Path] = []
    runtime_cs: list[Path] = []
    firstpass_cs: list[Path] = []
    main_cs: list[Path] = []
    editor_cs: list[Path] = []

    for cs in sorted(assets.rglob("*.cs")):
        rel_parts = cs.relative_to(assets).parts
        # Skip Unity _Recovery scratch folder if any
        if rel_parts and rel_parts[0] == "_Recovery":
            continue
        if "Editor" in rel_parts:
            editor_cs.append(cs)
        elif updates_root in cs.parents:
            updates_cs.append(cs)
        elif runtime_root in cs.parents:
            runtime_cs.append(cs)
        elif plugins_root in cs.parents:
            firstpass_cs.append(cs)
        else:
            main_cs.append(cs)

    return {
        "Eclipse.Updates": updates_cs,
        "Eclipse.Runtime": runtime_cs,
        "Assembly-CSharp-firstpass": firstpass_cs,
        "Assembly-CSharp": main_cs,
        "Assembly-CSharp-Editor": editor_cs,
    }


def compile_profile(
    profile_name: str,
    project_dir: Path,
    unity_ver: str,
    platform_defines: list[str],
    is_ps5: bool,
    out_dir: Path,
    dotnet_exe: Path,
    csc_dll: Path,
    netstandard_dir: Path,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    bcl_refs = collect_bcl_refs(netstandard_dir)
    engine_refs = collect_engine_refs(unity_ver)
    plugin_dlls = sorted((project_dir / "Assets/Plugins").rglob("*.dll"))

    base_defines = list(UNITY_2022_COMMON_DEFINES)
    if unity_ver.startswith("6000"):
        base_defines.extend(UNITY_6000_EXTRA_DEFINES)
    defines = base_defines + platform_defines

    assemblies_results: list[dict] = []

    # 1. If UNITY_PS5 and no native UnityEngine.PS5Module.dll present, build our clean PS5Module ref shim
    ps5_extra_refs: list[Path] = []
    if is_ps5:
        has_real_ps5_mod = any(r.name.lower() == "unityengine.ps5module.dll" for r in engine_refs)
        if not has_real_ps5_mod:
            shim_res = run_csc(
                dotnet_exe,
                csc_dll,
                out_dir / "UnityEngine.PS5Module.dll",
                [REF_SHIMS_DIR / "UnityEngine.PS5Module.Shim.cs"],
                bcl_refs + engine_refs,
                defines,
            )
            assemblies_results.append(shim_res)
            if shim_res["exitCode"] != 0:
                return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}
            ps5_extra_refs.append(out_dir / "UnityEngine.PS5Module.dll")

        # Compile com.unity.inputsystem.ps5 from source (from project Packages/ or sibling PS5NativeProject/Packages/)
        ps5_input_src_dir = project_dir / "Packages/com.unity.inputsystem.ps5/InputSystem"
        if not ps5_input_src_dir.is_dir():
            ps5_input_src_dir = PIPELINE_ROOT / "PS5NativeProject/Packages/com.unity.inputsystem.ps5/InputSystem"
        if ps5_input_src_dir.is_dir():
            ps5_input_sources = sorted(ps5_input_src_dir.rglob("*.cs"))
            ps5_input_defines = defines + ["UNITY_INPUT_SYSTEM_CAN_SET_RUN_IN_BACKGROUND"]
            ps5_in_res = run_csc(
                dotnet_exe,
                csc_dll,
                out_dir / "Unity.InputSystem.PS5.dll",
                ps5_input_sources,
                bcl_refs + engine_refs + ps5_extra_refs,
                ps5_input_defines,
                allow_unsafe=True,
            )
            assemblies_results.append(ps5_in_res)
            if ps5_in_res["exitCode"] != 0:
                return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}
            ps5_extra_refs.append(out_dir / "Unity.InputSystem.PS5.dll")

    # 1b. FidelityFX.FSR embedded package (release-1.1.3)
    fsr_runtime_dir = project_dir / "Packages/fidelityfx.fsr/Runtime"
    extra_pkg_dlls: list[Path] = []
    if fsr_runtime_dir.is_dir():
        fsr_sources = sorted(fsr_runtime_dir.rglob("*.cs"))
        if fsr_sources:
            fsr_res = run_csc(
                dotnet_exe,
                csc_dll,
                out_dir / "FidelityFX.FSR.dll",
                fsr_sources,
                bcl_refs + engine_refs,
                defines,
                allow_unsafe=False,
            )
            assemblies_results.append(fsr_res)
            if fsr_res["exitCode"] != 0:
                return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}
            extra_pkg_dlls.append(out_dir / "FidelityFX.FSR.dll")

    # 2. MoonSharp.Interpreter (from embedded package if present, else cached DLL)
    moonsharp_pkg = project_dir / "Packages/org.moonsharp.moonsharp"
    moonsharp_dll = MANAGED_REFS / "MoonSharp.Interpreter.dll"
    if moonsharp_pkg.is_dir():
        ms_sources = [
            p for p in sorted(moonsharp_pkg.rglob("*.cs"))
            if not any(part in ("Tests", "Tutorial", "Samples~") for part in p.parts)
        ]
        if ms_sources:
            ms_res = run_csc(
                dotnet_exe,
                csc_dll,
                out_dir / "MoonSharp.Interpreter.dll",
                ms_sources,
                bcl_refs + engine_refs,
                defines,
            )
            assemblies_results.append(ms_res)
            if ms_res["exitCode"] != 0:
                return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}
            moonsharp_dll = out_dir / "MoonSharp.Interpreter.dll"

    src_groups = collect_project_sources(project_dir)

    # 3. Eclipse.Updates (noEngineReferences: true in asmdef, but autoReferenced: true includes Newtonsoft.Json.dll)
    newtonsoft_dll = PRIOR_NATIVE_LIB / "PackageCache/com.unity.nuget.newtonsoft-json@3.2.2/Runtime/Newtonsoft.Json.dll"
    updates_refs = bcl_refs + ([newtonsoft_dll] if newtonsoft_dll.is_file() else [])
    updates_dll = out_dir / "Eclipse.Updates.dll"
    up_res = run_csc(
        dotnet_exe,
        csc_dll,
        updates_dll,
        src_groups["Eclipse.Updates"],
        updates_refs,
        defines,
        allow_unsafe=False,
    )
    assemblies_results.append(up_res)
    if up_res["exitCode"] != 0:
        return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}

    # 4. Eclipse.Runtime
    runtime_dll = out_dir / "Eclipse.Runtime.dll"
    rt_res = run_csc(
        dotnet_exe,
        csc_dll,
        runtime_dll,
        src_groups["Eclipse.Runtime"],
        bcl_refs + engine_refs + ps5_extra_refs + extra_pkg_dlls + plugin_dlls + [moonsharp_dll, updates_dll],
        defines,
        allow_unsafe=True,
    )
    assemblies_results.append(rt_res)
    if rt_res["exitCode"] != 0:
        return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}

    # 5. Assembly-CSharp-firstpass
    firstpass_dll = out_dir / "Assembly-CSharp-firstpass.dll"
    fp_res = run_csc(
        dotnet_exe,
        csc_dll,
        firstpass_dll,
        src_groups["Assembly-CSharp-firstpass"],
        bcl_refs + engine_refs + ps5_extra_refs + extra_pkg_dlls + plugin_dlls + [moonsharp_dll, updates_dll, runtime_dll],
        defines,
        allow_unsafe=True,
    )
    assemblies_results.append(fp_res)
    if fp_res["exitCode"] != 0:
        return {"profile": profile_name, "passed": False, "assemblies": assemblies_results}

    # 6. Assembly-CSharp
    main_dll = out_dir / "Assembly-CSharp.dll"
    main_res = run_csc(
        dotnet_exe,
        csc_dll,
        main_dll,
        src_groups["Assembly-CSharp"],
        bcl_refs + engine_refs + ps5_extra_refs + extra_pkg_dlls + plugin_dlls + [moonsharp_dll, updates_dll, runtime_dll, firstpass_dll],
        defines,
        allow_unsafe=True,
    )
    assemblies_results.append(main_res)

    passed = all(r["exitCode"] == 0 for r in assemblies_results)
    return {
        "profile": profile_name,
        "project": str(project_dir),
        "unityVersion": unity_ver,
        "defines": platform_defines,
        "passed": passed,
        "totalErrors": sum(r["errorCount"] for r in assemblies_results),
        "assemblies": assemblies_results,
    }


def verify_ps5_editor_build_script(
    project_dir: Path,
    unity_ver: str,
    out_dir: Path,
    dotnet_exe: Path,
    csc_dll: Path,
    netstandard_dir: Path,
) -> dict:
    # Compile EclipsePs5Build.cs under UNITY_EDITOR against minimal UnityEditor BuildPipeline/PlayerSettings contract
    # (or real UnityEditor.CoreModule.dll if Unity Editor is installed)
    bcl_refs = collect_bcl_refs(netstandard_dir)
    engine_refs = collect_engine_refs(unity_ver)
    editor_shim_cs = REF_SHIMS_DIR / "UnityEditor.BuildContract.Shim.cs"
    defines = list(UNITY_2022_COMMON_DEFINES) + (UNITY_6000_EXTRA_DEFINES if unity_ver.startswith("6000") else []) + [
        "UNITY_EDITOR", "UNITY_EDITOR_64", "UNITY_EDITOR_WIN", "UNITY_PS5",
    ]

    has_real_editor = any(r.name.lower() == "unityeditor.coremodule.dll" for r in engine_refs)
    extra_refs: list[Path] = []
    if not has_real_editor:
        shim_res = run_csc(
            dotnet_exe,
            csc_dll,
            out_dir / "UnityEditor.BuildContract.Shim.dll",
            [editor_shim_cs],
            bcl_refs + engine_refs,
            defines,
            allow_unsafe=False,
        )
        if shim_res["exitCode"] != 0:
            return {"profile": f"ECLIPSE_PS5_BUILD_EDITOR_{unity_ver}", "passed": False, "assemblies": [shim_res]}
        extra_refs.append(out_dir / "UnityEditor.BuildContract.Shim.dll")

    ps5_editor_cs = sorted((project_dir / "Assets/Editor").glob("EclipsePs5*.cs"))
    res = run_csc(
        dotnet_exe,
        csc_dll,
        out_dir / "EclipsePs5EditorCheck.dll",
        ps5_editor_cs,
        bcl_refs + engine_refs + extra_refs,
        defines,
        allow_unsafe=False,
    )
    return {
        "profile": f"ECLIPSE_PS5_BUILD_EDITOR_{unity_ver}",
        "project": str(project_dir),
        "unityVersion": unity_ver,
        "passed": res["exitCode"] == 0,
        "totalErrors": res["errorCount"],
        "assemblies": [res],
    }


def try_run_official_unity2022_batchmode(ps5_project_dir: Path, out_root: Path) -> dict:
    candidates = [
        TOOLCHAINS_ROOT / "Unity2022/Editor/Unity.exe",
        TOOLCHAINS_ROOT / "Unity2022/2022.3.5f1/Editor/Unity.exe",
        Path(r"C:\Program Files\Unity\Hub\Editor\2022.3.5f1\Editor\Unity.exe"),
    ]
    editor = next((p for p in candidates if p.is_file()), None)
    if editor is None:
        return {
            "attempted": False,
            "reason": "Official Unity 2022.3.5f1 Editor/Unity.exe is not installed on disk yet (blocked on elevated Windows installer).",
        }
    batch_out = out_root / "Unity2022BatchmodeValidation"
    batch_out.mkdir(parents=True, exist_ok=True)
    env = dict(**__import__("os").environ)
    env["ECLIPSE_PS5_OUTPUT"] = str(batch_out)
    log_file = batch_out / "unity-validate.log"
    cmd = [
        str(editor),
        "-batchmode",
        "-nographics",
        "-quit",
        "-projectPath", str(ps5_project_dir),
        "-executeMethod", "EclipsePs5Build.ValidateProjectOnly",
        "-logFile", str(log_file),
    ]
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
    validation_json = batch_out / "project-validation.json"
    return {
        "attempted": True,
        "editor": str(editor),
        "exitCode": proc.returncode,
        "passed": proc.returncode == 0 and validation_json.is_file(),
        "validationReceipt": json.loads(validation_json.read_text(encoding="utf-8")) if validation_json.is_file() else None,
        "logFile": str(log_file),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ps5-project", type=Path, default=PIPELINE_ROOT / "PS5NativeProject")
    parser.add_argument("--main-project", type=Path, default=WORKSPACE_ROOT / "ProjectEclipse")
    parser.add_argument("--out-dir", type=Path, default=PIPELINE_ROOT / "BuildChecks/ManagedCompile")
    parser.add_argument("--skip-unity-batchmode", action="store_true")
    args = parser.parse_args()

    dotnet_exe, csc_dll, netstandard_dir = find_dotnet_and_csc()
    out_root = args.out_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    profiles = [
        compile_profile(
            "PS5_PLAYER_2022",
            args.ps5_project.resolve(),
            "2022.3.5",
            ["UNITY_PS5", "PLATFORM_PS5"],
            is_ps5=True,
            out_dir=out_root / "PS5_PLAYER_2022",
            dotnet_exe=dotnet_exe,
            csc_dll=csc_dll,
            netstandard_dir=netstandard_dir,
        ),
        compile_profile(
            "PS5_STANDALONE_2022",
            args.ps5_project.resolve(),
            "2022.3.5",
            ["UNITY_STANDALONE_WIN", "UNITY_STANDALONE", "PLATFORM_STANDALONE_WIN", "PLATFORM_STANDALONE"],
            is_ps5=False,
            out_dir=out_root / "PS5_STANDALONE_2022",
            dotnet_exe=dotnet_exe,
            csc_dll=csc_dll,
            netstandard_dir=netstandard_dir,
        ),
        compile_profile(
            "MAIN_STANDALONE_6000",
            args.main_project.resolve(),
            "6000.6.6",
            ["UNITY_STANDALONE_WIN", "UNITY_STANDALONE", "PLATFORM_STANDALONE_WIN", "PLATFORM_STANDALONE"],
            is_ps5=False,
            out_dir=out_root / "MAIN_STANDALONE_6000",
            dotnet_exe=dotnet_exe,
            csc_dll=csc_dll,
            netstandard_dir=netstandard_dir,
        ),
        compile_profile(
            "MAIN_IOS_6000",
            args.main_project.resolve(),
            "6000.6.6",
            ["UNITY_IOS", "PLATFORM_IOS", "UNITY_IPHONE"],
            is_ps5=False,
            out_dir=out_root / "MAIN_IOS_6000",
            dotnet_exe=dotnet_exe,
            csc_dll=csc_dll,
            netstandard_dir=netstandard_dir,
        ),
        compile_profile(
            "MAIN_PS5_6000",
            args.main_project.resolve(),
            "6000.6.6",
            ["UNITY_PS5", "PLATFORM_PS5"],
            is_ps5=True,
            out_dir=out_root / "MAIN_PS5_6000",
            dotnet_exe=dotnet_exe,
            csc_dll=csc_dll,
            netstandard_dir=netstandard_dir,
        ),
        verify_ps5_editor_build_script(
            args.ps5_project.resolve(),
            "2022.3.5",
            out_root / "ECLIPSE_PS5_EDITOR_2022",
            dotnet_exe,
            csc_dll,
            netstandard_dir,
        ),
        verify_ps5_editor_build_script(
            args.main_project.resolve(),
            "6000.6.6",
            out_root / "ECLIPSE_PS5_EDITOR_6000",
            dotnet_exe,
            csc_dll,
            netstandard_dir,
        ),
    ]

    unity_batch = (
        {"attempted": False, "reason": "Skipped by --skip-unity-batchmode"}
        if args.skip_unity_batchmode
        else try_run_official_unity2022_batchmode(args.ps5_project.resolve(), out_root)
    )

    all_passed = all(p["passed"] for p in profiles) and (not unity_batch.get("attempted") or unity_batch.get("passed"))
    report = {
        "verifiedUtc": datetime.now(timezone.utc).isoformat(),
        "roslynCompiler": str(csc_dll),
        "allPassed": all_passed,
        "profiles": profiles,
        "unity2022Batchmode": unity_batch,
    }
    report_path = PIPELINE_ROOT / "Evidence/managed-compile-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    for p in profiles:
        status = "PASS" if p["passed"] else "FAIL"
        tot_err = p.get("totalErrors", sum(a["errorCount"] for a in p.get("assemblies", [])))
        print(f"[{status}] {p['profile']} (errors={tot_err})")
        for asm in p["assemblies"]:
            print(f"   - {asm['assembly']:32s} sources={asm['sourceCount']:4d} errors={asm['errorCount']} warnings={asm['warningCount']}")
            for err in asm["errors"][:10]:
                print(f"       {err}")
    print(f"[Unity2022 Batchmode] attempted={unity_batch.get('attempted')} passed={unity_batch.get('passed')} ({unity_batch.get('reason', 'ok')})")

    if not all_passed:
        sys.exit(1)


if __name__ == "__main__":
    main()
