"""Compile-check Assets/Editor/EclipseIosBuild.cs and EclipseIosPostprocess.cs with dotnet."""
from pathlib import Path
import shutil
import subprocess
import sys

import Config

UNITY_REFS = {
    "6000.6.6": Config.TOOLCHAINS_ROOT / "ManagedRefs" / "NuGetUnity" / "6000.6.6" / "lib" / "netstandard2.0",
    "2022.3.5": Config.TOOLCHAINS_ROOT / "ManagedRefs" / "NuGetUnity" / "2022.3.5" / "lib" / "netstandard2.0",
}

STUBS = r"""
using System;
using UnityEngine;
using UnityEngine.Rendering;

namespace UnityEditor
{
    public class MenuItemAttribute : Attribute { public MenuItemAttribute(string itemName) { } }
    public enum BuildTargetGroup { iOS = 4 }
    public enum BuildTarget { iOS = 9 }
    public enum ScriptingImplementation { IL2CPP = 1 }
    public enum ManagedStrippingLevel { Minimal = 4 }
    public enum iOSSdkVersion { DeviceSDK = 988 }
    public enum iOSTargetDevice { iPhoneAndiPad = 2 }
    public enum UIOrientation { AutoRotation = 4 }
    public enum Il2CppCompilerConfiguration { Debug, Release, Master }
    [Flags] public enum BuildOptions { None = 0, CompressWithLz4HC = 1 }
    public enum ImportAssetOptions { ForceSynchronousImport = 1 }
    public struct EditorBuildSettingsScene { public bool enabled; public string path; }
    public static class EditorBuildSettings { public static EditorBuildSettingsScene[] scenes; }
    public static class EditorUserBuildSettings { public static BuildTarget activeBuildTarget; }
    public static class AssetDatabase
    {
        public static void ImportAsset(string p, ImportAssetOptions o) { }
        public static void SaveAssets() { }
    }
    public class AssetImporter
    {
        public static AssetImporter GetAtPath(string p) => null;
        public void SaveAndReimport() { }
    }
    public class PluginImporter : AssetImporter
    {
        public void SetCompatibleWithAnyPlatform(bool v) { }
        public void SetCompatibleWithEditor(bool v) { }
        public void SetCompatibleWithPlatform(BuildTarget t, bool v) { }
    }
    public static class PlayerSettings
    {
        public static string bundleVersion;
        public static UIOrientation defaultInterfaceOrientation;
        public static bool allowedAutorotateToPortrait, allowedAutorotateToPortraitUpsideDown;
        public static bool allowedAutorotateToLandscapeLeft, allowedAutorotateToLandscapeRight;
        public static bool runInBackground, statusBarHidden;
        public static void SetScriptingBackend(Build.NamedBuildTarget t, ScriptingImplementation s) { }
        public static void SetManagedStrippingLevel(Build.NamedBuildTarget t, ManagedStrippingLevel m) { }
        public static void SetApplicationIdentifier(Build.NamedBuildTarget t, string id) { }
        public static void SetUseDefaultGraphicsAPIs(BuildTarget t, bool v) { }
        public static void SetGraphicsAPIs(BuildTarget t, GraphicsDeviceType[] apis) { }
        public static Il2CppCompilerConfiguration GetIl2CppCompilerConfiguration(Build.NamedBuildTarget t) => default;
        public static void SetIl2CppCompilerConfiguration(Build.NamedBuildTarget t, Il2CppCompilerConfiguration c) { }
        public static string GetAdditionalIl2CppArgs() => "";
        public static void SetAdditionalIl2CppArgs(string a) { }
        public static class iOS
        {
            public static string targetOSVersionString, buildNumber;
            public static iOSSdkVersion sdkVersion;
            public static iOSTargetDevice targetDevice;
            public static bool appleEnableAutomaticSigning;
        }
    }
    public struct BuildPlayerOptions
    {
        public string[] scenes;
        public BuildTarget target;
        public string locationPathName;
        public BuildOptions options;
    }
    public static class BuildPipeline
    {
        public static bool IsBuildTargetSupported(BuildTargetGroup g, BuildTarget t) => true;
        public static Build.Reporting.BuildReport BuildPlayer(BuildPlayerOptions o) => null;
    }
}
namespace UnityEditor.Build
{
    public struct NamedBuildTarget { public static readonly NamedBuildTarget iOS = default; }
    public class BuildFailedException : Exception { public BuildFailedException(string m) : base(m) { } }
}
namespace UnityEditor.Build.Reporting
{
    public enum BuildResult { Succeeded }
    public struct BuildSummary { public BuildResult result; public int totalErrors; }
    public class BuildReport { public BuildSummary summary; }
}
namespace UnityEditor.Callbacks
{
    public class PostProcessBuildAttribute : Attribute { public PostProcessBuildAttribute(int order) { } }
}
namespace UnityEditor.iOS.Xcode
{
    using System.Collections.Generic;
    public class PlistElement { public string AsString() => null; }
    public class PlistElementArray : PlistElement
    {
        public List<PlistElement> values = new List<PlistElement>();
        public PlistElementDict AddDict() => new PlistElementDict();
        public void AddString(string s) { }
    }
    public class PlistElementDict : PlistElement
    {
        public Dictionary<string, PlistElement> values = new Dictionary<string, PlistElement>();
        public PlistElement this[string k] { get => null; set { } }
        public void SetString(string k, string v) { }
        public void SetBoolean(string k, bool v) { }
        public PlistElementDict CreateDict(string k) => new PlistElementDict();
        public PlistElementArray CreateArray(string k) => new PlistElementArray();
    }
    public class PlistDocument
    {
        public PlistElementDict root = new PlistElementDict();
        public void ReadFromFile(string p) { }
        public void WriteToFile(string p) { }
    }
    public class PBXProject
    {
        public static string GetPBXProjectPath(string o) => o;
        public void ReadFromFile(string p) { }
        public void WriteToFile(string p) { }
        public string GetUnityMainTargetGuid() => "";
        public string GetUnityFrameworkTargetGuid() => "";
        public void SetBuildProperty(string g, string n, string v) { }
        public void AddBuildProperty(string g, string n, string v) { }
        public void AddFrameworkToProject(string g, string f, bool w) { }
    }
}
"""


def main():
    Config.ensure_dirs()
    tmp = Config.TEMP_DIR / "cs-editor-check"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        (tmp / "UnityEditorStubs.cs").write_text(STUBS, encoding="utf-8")
        editor_dir = Config.PROJECT_DIR / "Assets" / "Editor"
        build_cs = editor_dir / "EclipseIosBuild.cs"
        post_cs = editor_dir / "EclipseIosPostprocess.cs"

        matrix = [
            ("Unity-6000.6.6-iOS", "6000.6.6", "netstandard2.1", "UNITY_EDITOR;UNITY_IOS;UNITY_6000_0_OR_NEWER"),
            ("Unity-6000.6.6-Standalone", "6000.6.6", "netstandard2.1", "UNITY_EDITOR;UNITY_STANDALONE_WIN;UNITY_6000_0_OR_NEWER"),
            ("Unity-2022.3.5-PS5", "2022.3.5", "netstandard2.1", "UNITY_EDITOR;UNITY_PS5;UNITY_2022_3_OR_NEWER"),
        ]
        for label, ver, tfm, defines in matrix:
            core_dll = UNITY_REFS[ver] / "UnityEngine.CoreModule.dll"
            assert core_dll.is_file(), f"Missing {core_dll}"
            csproj = tmp / f"{label}.csproj"
            csproj.write_text(
                f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>{tfm}</TargetFramework>
    <LangVersion>9.0</LangVersion>
    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
    <DefineConstants>{defines}</DefineConstants>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="{core_dll}" />
    <Compile Include="UnityEditorStubs.cs" />
    <Compile Include="{build_cs}" />
    <Compile Include="{post_cs}" />
  </ItemGroup>
</Project>""",
                encoding="utf-8",
            )
            res = subprocess.run(
                ["dotnet", "build", str(csproj), "-nologo", "-v", "minimal", "--no-incremental"],
                capture_output=True,
                text=True,
            )
            print(f"=== {label} (rc={res.returncode}) ===")
            if res.stdout.strip():
                print(res.stdout.strip())
            if res.stderr.strip():
                print(res.stderr.strip())
            if res.returncode != 0:
                sys.exit(res.returncode)
        print("ROSLYN_EDITOR_CHECKS_PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
