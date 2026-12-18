// Minimal UnityEditor contract shim to type-check EclipsePs5*.cs under Roslyn when UnityEditor.CoreModule.dll is not installed.
using System;

namespace UnityEditor
{
    [AttributeUsage(AttributeTargets.Method, AllowMultiple = true)]
    public sealed class MenuItem : Attribute
    {
        public MenuItem(string itemName) { }
        public MenuItem(string itemName, bool isValidateFunction) { }
        public MenuItem(string itemName, bool isValidateFunction, int priority) { }
    }

    public enum BuildTargetGroup
    {
        Unknown = 0,
        Standalone = 1,
        iOS = 4,
        Android = 13,
        PS4 = 19,
        PS5 = 44,
    }

    public enum BuildTarget
    {
        StandaloneWindows64 = 19,
        iOS = 9,
        Android = 13,
        PS4 = 31,
        PS5 = 44,
    }

    [Flags]
    public enum BuildOptions
    {
        None = 0,
        Development = 1,
        CompressWithLz4 = 1 << 18,
        CompressWithLz4HC = 1 << 19,
    }

    public enum ScriptingImplementation
    {
        Mono2x = 0,
        IL2CPP = 1,
    }

    public sealed class EditorBuildSettingsScene
    {
        public bool enabled;
        public string path;
    }

    public static class EditorBuildSettings
    {
        public static EditorBuildSettingsScene[] scenes = Array.Empty<EditorBuildSettingsScene>();
    }

    public static class EditorUserBuildSettings
    {
        public static BuildTarget activeBuildTarget => BuildTarget.PS5;
    }

    public static class PlayerSettings
    {
        public static string bundleVersion { get; set; } = "1.1.3";
        public static void SetScriptingBackend(BuildTargetGroup targetGroup, ScriptingImplementation backend) { }
    }

    [Flags]
    public enum ImportAssetOptions
    {
        Default = 0,
        ForceUpdate = 1,
        ForceSynchronousImport = 8,
    }

    public static class AssetDatabase
    {
        public static void SaveAssets() { }
        public static void ImportAsset(string path, ImportAssetOptions options = ImportAssetOptions.Default) { }
    }

    public class AssetImporter
    {
        public static AssetImporter GetAtPath(string path) => new PluginImporter();
        public void SaveAndReimport() { }
    }

    public sealed class PluginImporter : AssetImporter
    {
        public void SetCompatibleWithAnyPlatform(bool enable) { }
        public void SetCompatibleWithEditor(bool enable) { }
        public void SetCompatibleWithPlatform(BuildTarget platform, bool enable) { }
    }

    public struct BuildPlayerOptions
    {
        public string[] scenes;
        public string locationPathName;
        public BuildTargetGroup targetGroup;
        public BuildTarget target;
        public BuildOptions options;
    }

    public static class BuildPipeline
    {
        public static bool IsBuildTargetSupported(BuildTargetGroup buildTargetGroup, BuildTarget target) => true;
        public static Build.Reporting.BuildReport BuildPlayer(BuildPlayerOptions buildPlayerOptions) => new Build.Reporting.BuildReport();
    }
}

namespace UnityEditor.Build
{
    public class BuildFailedException : Exception
    {
        public BuildFailedException(string message) : base(message) { }
    }
}

namespace UnityEditor.Build.Reporting
{
    public enum BuildResult
    {
        Unknown = 0,
        Succeeded = 1,
        Failed = 2,
        Cancelled = 3,
    }

    public struct BuildSummary
    {
        public BuildResult result;
        public int totalErrors;
        public int totalWarnings;
        public ulong totalSize;
    }

    public sealed class BuildReport
    {
        public BuildSummary summary;
    }
}
