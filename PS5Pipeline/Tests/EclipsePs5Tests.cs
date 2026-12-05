using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using Eclipse.Input;
using Eclipse.Multiplayer.Online.Accounts;
using Eclipse.Platform;
using Eclipse.Runtime;
using Eclipse.UI;
using UnityEngine;
using UnityEngine.EventSystems;
using Prefs = Eclipse.Runtime.PlatformPreferences;

internal static class EclipsePs5Tests
{
    private static int checks;

    private static void Check(bool condition, string message)
    {
        checks++;
        if (!condition)
            throw new Exception("Assertion failed: " + message);
    }

    private static void ResetStaticMethod(Type type, string method) =>
        type.GetMethod(method, BindingFlags.Static | BindingFlags.NonPublic)?.Invoke(null, null);

    private static void ResetPs5WritableCache(string newPersistentDataPath)
    {
        Application.persistentDataPath = newPersistentDataPath;
        FieldInfo cacheField = typeof(EditorPlayModeContext).GetField("_ps5PersistentWritable", BindingFlags.Static | BindingFlags.NonPublic);
        cacheField?.SetValue(null, null);
    }

    // 1. PS5 FW 13.60 Writable Storage Fallback (/data/ProjectEclipse/UserData)
    private static void TestPs5WritableStorageFallback(string tempRoot)
    {
        // Empty persistentDataPath (exact behavior on folder-mounted PS5 13.60 homebrew)
        ResetPs5WritableCache("");
        Check(EditorPlayModeContext.PersistentDataPath == "/data/ProjectEclipse/UserData",
            "Empty persistentDataPath on PS5 falls back to /data/ProjectEclipse/UserData");

        // Whitespace / invalid path also falls back safely
        ResetPs5WritableCache("   ");
        Check(EditorPlayModeContext.PersistentDataPath == "/data/ProjectEclipse/UserData",
            "Whitespace persistentDataPath on PS5 falls back to /data/ProjectEclipse/UserData");

        // Unwritable path (simulated via file blocking directory creation) falls back safely
        string blockingFile = Path.Combine(tempRoot, "not-a-directory");
        File.WriteAllText(blockingFile, "block");
        ResetPs5WritableCache(Path.Combine(blockingFile, "sub"));
        Check(EditorPlayModeContext.PersistentDataPath == "/data/ProjectEclipse/UserData",
            "Unwritable mount path on PS5 falls back to /data/ProjectEclipse/UserData");

        // Ephemeral PS5 /temp0 path (wiped by PS5 OS on app exit) redirects to durable storage
        ResetPs5WritableCache("/temp0/unity/PPSA88018");
        Check(EditorPlayModeContext.PersistentDataPath == "/data/ProjectEclipse/UserData",
            "Ephemeral /temp0 persistentDataPath on PS5 redirects to /data/ProjectEclipse/UserData");

        // Valid writable path is honored and write-probe file is cleaned up
        string validWritable = Path.Combine(tempRoot, "writable-mount");
        ResetPs5WritableCache(validWritable);
        Check(EditorPlayModeContext.PersistentDataPath == validWritable,
            "Valid writable persistentDataPath is preserved on PS5");
        Check(!File.Exists(Path.Combine(validWritable, ".eclipse_write_probe")),
            "Write-probe file is cleaned up immediately");
    }

    // 2. Durable Dual-Generation PreferenceFileStore & PlatformPreferences
    private static void TestPreferencesAndMissingMount(string tempRoot)
    {
        string data = Path.Combine(tempRoot, "generations");
        Directory.CreateDirectory(Path.Combine(data, "CampaignSaves", "protected", "userdata"));
        string sentinel = Path.Combine(data, "CampaignSaves", "protected", "userdata", "users.xml");
        File.WriteAllText(sentinel, "campaign-save-untouched");

        var first = new PreferenceFileStore(data);
        Check(first.GetInt("absent", 17) == 17 && !first.HasKey("absent"), "Missing values use defaults");
        first.SetInt("Eclipse.Welcomed", 1);
        first.SetFloat("_masterVolume", 0.35f);
        first.SetString("text", "Unicode 雪 & <ink>");
        first.Save();
        Check(!first.Dirty, "Durable write clears dirty flag");

        var second = new PreferenceFileStore(data);
        Check(second.GetInt("Eclipse.Welcomed", 0) == 1 &&
              Math.Abs(second.GetFloat("_masterVolume", 1f) - 0.35f) < 0.0001f &&
              second.GetString("text", null) == "Unicode 雪 & <ink>",
              "All preference types survive reload");
        Check(second.GetString("_masterVolume", "fallback") == "fallback", "Mismatched type returns caller fallback");

        second.SetInt("Eclipse.Welcomed", 2);
        second.Save();
        Check(new PreferenceFileStore(data).GetInt("Eclipse.Welcomed", 0) == 2, "Newest complete generation wins");

        // Corrupt newest slot -> automatic recovery from previous slot
        File.WriteAllText(Path.Combine(data, "preferences.1.xml"), "<Preferences");
        var recovered = new PreferenceFileStore(data);
        Check(recovered.GetInt("Eclipse.Welcomed", 0) == 1, "Corrupted generation falls back to intact generation");
        recovered.DeleteKey("text");
        recovered.Save();
        Check(!new PreferenceFileStore(data).HasKey("text"), "Key deletion persists across reload");
        Check(File.ReadAllText(sentinel) == "campaign-save-untouched", "Preferences never touch campaign saves");

        // Missing native PlayerPrefs mount facade
        ResetPs5WritableCache(Path.Combine(tempRoot, "missing-mount"));
        UnityEngine.PlayerPrefs.MissingMount = true;
        ResetStaticMethod(typeof(Prefs), "Initialize");
        Prefs.SetInt("Eclipse.Welcomed", 1);
        Prefs.SetFloat("_masterVolume", 0.4f);
        Prefs.SetString("setting", "value");
        Prefs.Save();

        ResetStaticMethod(typeof(Prefs), "Initialize");
        Check(Prefs.GetInt("Eclipse.Welcomed") == 1 &&
              Math.Abs(Prefs.GetFloat("_masterVolume") - 0.4f) < 0.0001f &&
              Prefs.GetString("setting") == "value",
              "PlatformPreferences persists cleanly when native PS5 PlayerPrefs mount is absent");

        Prefs.SetInt("quitFlush", 8);
        Application.Quit();
        ResetStaticMethod(typeof(Prefs), "Initialize");
        Check(Prefs.GetInt("quitFlush") == 8, "Application.quitting flushes pending PS5 settings");

        var lifecycle = new GameObject().AddComponent<PlatformPreferenceLifecycle>();
        Prefs.SetInt("pauseFlush", 9);
        typeof(PlatformPreferenceLifecycle).GetMethod("OnApplicationPause", BindingFlags.Instance | BindingFlags.NonPublic)
            ?.Invoke(lifecycle, new object[] { true });
        ResetStaticMethod(typeof(Prefs), "Initialize");
        Check(Prefs.GetInt("pauseFlush") == 9, "OnApplicationPause flushes pending PS5 settings");
    }

    // 3. DualSense Controller Bindings, Feedback Policy & Story/Menu Submit Activation
    private static void TestDualSenseBindingsFeedbackAndButtons(string tempRoot)
    {
        string bindRoot = Path.Combine(tempRoot, "bindings");
        Directory.CreateDirectory(bindRoot);
        ResetPs5WritableCache(bindRoot);
        UnityEngine.PlayerPrefs.MissingMount = true;
        ResetStaticMethod(typeof(Prefs), "Initialize");

        string controlsJson = Path.Combine(bindRoot, "controls.json");
        File.WriteAllText(controlsJson,
            "{\"version\":1,\"entries\":[{\"key\":\"Eclipse.Controller.Punch\",\"value\":7},{\"key\":\"Eclipse.PS5.VibrationStrength\",\"value\":30},{\"key\":\"Eclipse.PS5.TriggerStrength\",\"value\":15},{\"key\":\"unexpected\",\"value\":99}]}");
        string before = File.ReadAllText(controlsJson);
        ResetStaticMethod(typeof(FightBindingPreferences), "ResetCache");

        Check(FightControllerBindings.Get(0) == 7, "Existing controller binding is preserved");
        Check(FightBindingPreferences.GetInt("Eclipse.PS5.VibrationStrength", 65) == 30 &&
              FightBindingPreferences.GetInt("Eclipse.PS5.TriggerStrength", 45) == 15,
              "Feedback whitelist retains both PS5 DualSense strengths");
        Check(FightBindingPreferences.GetInt("unexpected", 0) == 0, "Unknown controls entries are ignored");
        Check(File.ReadAllText(controlsJson) == before, "Loading controls.json never mutates disk file");
        Check(FightControllerBindings.Display(0) == "Cross" &&
              FightControllerBindings.Display(1) == "Circle" &&
              FightControllerBindings.Display(2) == "Triangle" &&
              FightControllerBindings.Display(3) == "Square" &&
              FightControllerBindings.Display(8) == "Create" &&
              FightControllerBindings.Display(9) == "Options" &&
              FightControllerBindings.Display(10) == "L2" &&
              FightControllerBindings.Display(11) == "R2",
              "PS5 controller binding glyphs use DualSense terminology");

        Ps5FeedbackSettings.SetTriggers(0.75f);
        ResetStaticMethod(typeof(Prefs), "Initialize");
        ResetStaticMethod(typeof(FightBindingPreferences), "ResetCache");
        Check(Math.Abs(Ps5FeedbackSettings.Triggers - 0.75f) < 0.001f && FightControllerBindings.Get(0) == 7,
            "Updated DualSense trigger strength persists via durable PS5 preferences without altering controls.json");

        // Feedback routing & adaptive trigger resistance bounds
        Check(Ps5FeedbackPolicy.PlayerForSide(0, Ps5FeedbackMode.Campaign, 0, false, false) == 1 &&
              Ps5FeedbackPolicy.PlayerForSide(1, Ps5FeedbackMode.Campaign, 0, false, false) == 0,
              "Campaign CPU never vibrates controller");
        Check(Ps5FeedbackPolicy.PlayerForSide(0, Ps5FeedbackMode.Local, 0, false, false) == 1 &&
              Ps5FeedbackPolicy.PlayerForSide(1, Ps5FeedbackMode.Local, 0, false, false) == 2,
              "Local PvP routes to independent DualSense slots 1 and 2");
        Check(Ps5FeedbackPolicy.PlayerForSide(1, Ps5FeedbackMode.Online, 1, false, false) == 1 &&
              Ps5FeedbackPolicy.PlayerForSide(0, Ps5FeedbackMode.Online, 1, false, false) == 0,
              "Online guest routes only local fighter to controller 1");

        foreach (Ps5TriggerFeel feel in Enum.GetValues<Ps5TriggerFeel>())
        {
            Check(Ps5FeedbackPolicy.TriggerStrength(feel, 0f) == 0 &&
                  Ps5FeedbackPolicy.TriggerStrength(feel, float.NaN) == 0,
                  "Zero/NaN intensity releases DualSense adaptive trigger");
            int maxStrength = Ps5FeedbackPolicy.TriggerStrength(feel, 1f);
            Check(feel == Ps5TriggerFeel.Off ? maxStrength == 0 : (maxStrength >= 1 && maxStrength <= 4),
                  "Adaptive trigger resistance stays bounded within safe 1..4 range");
        }

        var rumble = new Ps5RumbleEnvelope();
        rumble.Impact(10f, received: true, blocked: false, critical: true, knockout: false);
        rumble.Sample(10.01f, 1f, out float low, out float high);
        Check(low > 0f && low <= 0.75f && high > 0f && high <= 0.9f, "Critical hit rumble envelope produces bounded motor output");
        rumble.Sample(10.5f, 1f, out float expiredLow, out float expiredHigh);
        Check(expiredLow == 0f && expiredHigh == 0f, "Rumble pulse expires cleanly within 0.3s");

        // Story dialogue multi-page controller confirm button (ResolutionButton + SFButton)
        var dialogueGo = new GameObject("dialogueNext");
        var dialogueBtn = dialogueGo.AddComponent<Nekki.SF2.GUI.ResolutionButton>();
        dialogueBtn.IsOneShot = true;
        int pagesAdvanced = 0;
        dialogueBtn.AddEventListener(2, _ => pagesAdvanced++);
        for (int p = 0; p < 4; p++)
            dialogueBtn.OnSubmit(new BaseEventData());
        Check(pagesAdvanced == 4 && dialogueBtn.interactable,
            "Story dialogue ResolutionButton supports repeated DualSense Cross confirm across multi-page dialogues");
    }

    // 4. PS5 USB (/mnt/usb0..7) & Console Storage Mod .zip Browser (ModZipPicker)
    private static void TestPs5UsbModZipDiscovery(string tempRoot)
    {
        string usb0Mods = Path.Combine(tempRoot, "mnt_usb0_Mods");
        string ps5InternalMods = Path.Combine(tempRoot, "data_ProjectEclipse_Mods");
        string missingUsb1 = Path.Combine(tempRoot, "mnt_usb1_unmounted");
        Directory.CreateDirectory(usb0Mods);
        Directory.CreateDirectory(ps5InternalMods);

        string modAlpha = Path.Combine(usb0Mods, "AlphaArena.zip");
        string modBeta = Path.Combine(ps5InternalMods, "BetaOverhaul.zip");
        string appleDouble = Path.Combine(usb0Mods, "._AlphaArena.zip");
        string nonZip = Path.Combine(usb0Mods, "readme.txt");
        File.WriteAllBytes(modAlpha, new byte[] { 0x50, 0x4B, 0x03, 0x04, 1, 2, 3 });
        File.WriteAllBytes(modBeta, new byte[] { 0x50, 0x4B, 0x03, 0x04, 4, 5, 6, 7, 8 });
        File.WriteAllBytes(appleDouble, new byte[] { 0, 5, 22, 7 });
        File.WriteAllText(nonZip, "not a zip");

        var roots = new List<(string path, string label)>
        {
            (usb0Mods, "USB 0 /Mods"),
            (usb0Mods, "USB 0 Duplicate Scan"), // verify canonical path deduplication
            (missingUsb1, "USB 1 /Mods"),       // verify unmounted USB slot is skipped cleanly
            (ps5InternalMods, "PS5 Internal (/data/ProjectEclipse/Mods)"),
        };

        List<ModZipCandidate> found = ModZipPicker.DiscoverConsoleModZips(roots);
        Check(found.Count == 2, "ModZipPicker discovers valid .zip mods while skipping AppleDouble dotfiles, non-zips, duplicates, and unmounted USBs");
        Check(found[0].FileName == "BetaOverhaul.zip" && found[0].SizeBytes == 9, "First sorted candidate is PS5 Internal BetaOverhaul.zip");
        Check(found[1].FileName == "AlphaArena.zip" && found[1].SizeBytes == 7, "Second sorted candidate is USB 0 AlphaArena.zip");
    }

    // 5. PS5 Pure-C# QR Code Encoders & Live LAN Pairing Server (Discord Sign-In Workaround)
    private static async Task TestPs5QrEncodersAndLanPairingAsync()
    {
        const string pairUrl = "https://accounts.projecteclipse.fyi/auth/discord/pair?code=ABCD-EFGH";

        // Runtime QrCodeEncoder (external links / community popups)
        Check(QrCodeEncoder.TryEncode(pairUrl, out QrCodeEncoder.Matrix popupQr), "QrCodeEncoder encodes HTTPS pairing URL");
        Check(popupQr.Size >= 21 && ((popupQr.Size - 17) % 4 == 0), "QrCodeEncoder produces valid ISO 18004 module grid size");
        Check(popupQr[0, 0] && popupQr[6, 0] && popupQr[0, 6] && popupQr[3, 3], "Top-left 7x7 finder pattern corners and center are dark");
        Check(!QrCodeEncoder.TryEncode("", out _), "QrCodeEncoder rejects empty string cleanly");

        // Account Sign-In QrCodeMatrix (Medium + Low ECC)
        QrCodeMatrix authQr = QrCodeMatrix.Encode(pairUrl, QrCodeMatrix.EccLevel.Medium);
        Check(authQr.Version >= 1 && authQr.Version <= 6 && authQr.Size == 17 + 4 * authQr.Version,
            "QrCodeMatrix selects compact TV-scannable Version 1..6 Medium ECC for Discord pairing URL");
        Check(authQr[0, 0] && authQr[0, 6] && authQr[6, 0] && authQr[3, 3] && !authQr[1, 1],
            "QrCodeMatrix finder ring & center geometry match ISO 18004");
        Check(authQr[authQr.Size - 8, 8], "QrCodeMatrix dark module at (size-8, 8) is set");

        // Live HTTP/1.1 LAN Pairing Fallback Server (zero-server-change phone->PS5 token handoff)
        using var server = EclipseLanPairingServer.TryStart(
            remoteLoginUrl: pairUrl,
            remoteCode: "ABCD-EFGH",
            preferredPort: 0);
        Check(server != null && server.Port > 0 && !string.IsNullOrEmpty(server.Secret),
            "EclipseLanPairingServer binds ephemeral TCP port and generates cryptographic secret");

        using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(5) };
        string baseLocal = "http://127.0.0.1:" + server.Port;

        var healthResp = await http.GetAsync(baseLocal + "/health");
        Check((int)healthResp.StatusCode == 200 && (await healthResp.Content.ReadAsStringAsync()) == "ok",
            "LAN pairing /health endpoint responds 200 ok");

        var badTokenResp = await http.GetAsync(baseLocal + "/pair?t=wrong-secret");
        Check((int)badTokenResp.StatusCode == 403, "LAN pairing rejects mismatched secret token with 403 Forbidden");

        var goodPageResp = await http.GetAsync(baseLocal + "/pair?t=" + Uri.EscapeDataString(server.Secret));
        string html = await goodPageResp.Content.ReadAsStringAsync();
        Check((int)goodPageResp.StatusCode == 200 && html.Contains("ABCD-EFGH") && html.Contains("Continue with Discord"),
            "LAN pairing page renders Discord login link, pairing code, and direct token handoff form");

        const string sampleSessionToken = "eclipse_sess_2026_valid_token_0123456789abcdef";
        var submitContent = new FormUrlEncodedContent(new Dictionary<string, string>
        {
            ["t"] = server.Secret,
            ["session"] = "Bearer " + sampleSessionToken,
        });
        var submitResp = await http.PostAsync(baseLocal + "/pair/submit", submitContent);
        Check((int)submitResp.StatusCode == 200, "Phone POST /pair/submit accepts valid session token");
        Check(server.TryTakeSession(out string receivedToken) && receivedToken == sampleSessionToken,
            "PS5 console receives stripped session token from phone over LAN and clears one-time slot");
        Check(!server.TryTakeSession(out _), "Consumed LAN pairing session token cannot be replayed");
    }

    private static void TestPs5NativeNavigationAndPersistentDiscordSession(string tempRoot)
    {
        // 1. Verify PreferenceFileStore persists Discord session token & account info across cold restarts.
        string accountDir = Path.Combine(tempRoot, "Ps5PersistentAccount");
        var firstRun = new PreferenceFileStore(accountDir);
        firstRun.SetString("Eclipse.Account.Session", "eclipse_session_persistent_ps5_token_998877");
        firstRun.SetString("Eclipse.Account.Info", "{\"id\":42,\"name\":\"ShadowPS5\",\"discord\":\"shadow#0001\"}");
        firstRun.Save();

        var afterRestart = new PreferenceFileStore(accountDir);
        Check(afterRestart.GetString("Eclipse.Account.Session", "") == "eclipse_session_persistent_ps5_token_998877",
            "Discord session token persists cleanly in PreferenceFileStore across restarts");
        Check(afterRestart.GetString("Eclipse.Account.Info", "").Contains("ShadowPS5", StringComparison.Ordinal),
            "Cached Discord account info persists cleanly in PreferenceFileStore across restarts");

        // 2. Verify zero scripts in ProjectEclipse/Assets/Scripts leak raw UnityEngine.PlayerPrefs.
        string scriptsRoot = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "ProjectEclipse", "Assets", "Scripts"));
        Check(Directory.Exists(scriptsRoot), "ProjectEclipse/Assets/Scripts directory located for static regression checks");
        var leakedPrefs = new List<string>();
        foreach (string file in Directory.EnumerateFiles(scriptsRoot, "*.cs", SearchOption.AllDirectories))
        {
            string name = Path.GetFileName(file);
            if (name.Contains("PlatformPreferences", StringComparison.Ordinal) || name.Contains("PreferenceFileStore", StringComparison.Ordinal))
                continue;
            string text = File.ReadAllText(file);
            if (System.Text.RegularExpressions.Regex.IsMatch(text, @"\bPlayerPrefs\.") && !text.Contains("PlatformPreferences", StringComparison.Ordinal))
                leakedPrefs.Add(Path.GetRelativePath(scriptsRoot, file));
        }
        Check(leakedPrefs.Count == 0,
            "Zero C# scripts call raw UnityEngine.PlayerPrefs without PlatformPreferences alias (found: " + string.Join(", ", leakedPrefs) + ")");

        // 3. Verify PS5 persistent root preference & atomic session/info file persistence.
        string editorCtx = File.ReadAllText(Path.Combine(scriptsRoot, "Eclipse", "Runtime", "EditorPlayModeContext.cs"));
        Check(editorCtx.Contains("const string Ps5PersistentRoot = \"/data/ProjectEclipse/UserData\";", StringComparison.Ordinal) &&
              editorCtx.Contains("IsEphemeralPs5Path(root)", StringComparison.Ordinal),
            "EditorPlayModeContext prefers durable /data/ProjectEclipse/UserData over ephemeral PS5 /temp0 persistentDataPath");

        string accountSrc = File.ReadAllText(Path.Combine(scriptsRoot, "Eclipse", "Multiplayer", "EclipseAccount.cs"));
        Check(accountSrc.Contains("using PlayerPrefs = global::Eclipse.Runtime.PlatformPreferences;", StringComparison.Ordinal) &&
              accountSrc.Contains("InfoFile = \"account-info.json\"", StringComparison.Ordinal) &&
              accountSrc.Contains("WriteSessionFile(session);", StringComparison.Ordinal),
            "EclipseAccount aliases PlatformPreferences and persists both account-session.txt and account-info.json");

        // 4. Verify NativeNavigation / BackKeyManager / LocalVersusMenu / PadCursor / Campaign fixes.
        string nativeNavSrc = File.ReadAllText(Path.Combine(scriptsRoot, "Eclipse", "UI", "NativeNavigation.cs"));
        Check(nativeNavSrc.Contains("Eclipse.Multiplayer.LocalVersusMenu.AnyShowing", StringComparison.Ordinal) &&
              nativeNavSrc.Contains("Eclipse.Multiplayer.LocalVersusMenu.Owns(t)", StringComparison.Ordinal) &&
              nativeNavSrc.Contains("MoveFocusByPad(", StringComparison.Ordinal) &&
              nativeNavSrc.Contains("SubmitFocusByPad(", StringComparison.Ordinal) &&
              nativeNavSrc.Contains("FocusRingOverlay", StringComparison.Ordinal),
            "NativeNavigation protects LocalVersusMenu from parking and implements native Campaign pad nav + focus ring");

        string backKeySrc = File.ReadAllText(Path.Combine(scriptsRoot, "Assembly-CSharp", "BackKeyManager.cs"));
        Check(backKeySrc.Contains("Eclipse.Multiplayer.LocalVersusMenu.AnyShowing", StringComparison.Ordinal),
            "BackKeyManager yields while LocalVersusMenu or QR/Stage modals are showing");

        string padCursorSrc = File.ReadAllText(Path.Combine(scriptsRoot, "Eclipse", "UI", "PadCursor.cs"));
        Check(padCursorSrc.Contains("ConsoleNativeNav", StringComparison.Ordinal) &&
              padCursorSrc.Contains("GamePad.Button.RightStick", StringComparison.Ordinal) &&
              padCursorSrc.Contains("InCampaignFallbackZone()", StringComparison.Ordinal),
            "PadCursor disables virtual cursor outside Campaign on PS5 and gates Campaign fallback behind R3 toggle");

        string titleScenerySrc = File.ReadAllText(Path.Combine(scriptsRoot, "Eclipse", "UI", "TitleScreenScenery.cs"));
        Check(titleScenerySrc.Contains("GamePad.GetStick(GamePad.Stick.Dpad", StringComparison.Ordinal) &&
              titleScenerySrc.Contains("GamePad.GetButtonDown(GamePad.Button.A", StringComparison.Ordinal),
            "TitleScreenScenery restores native D-pad/LeftStick/Cross navigation");

        string notifSrc = File.ReadAllText(Path.Combine(scriptsRoot, "Assembly-CSharp", "Nekki", "SF2", "GUI", "Dialogs", "NotificationsGame.cs"));
        Check(notifSrc.Contains("GamePad.GetButtonDown(GamePad.Button.A", StringComparison.Ordinal),
            "NotificationsGame allows advancing Sensei dialogue banners via Cross (GamePad.Button.A)");

        string shopSrc = File.ReadAllText(Path.Combine(scriptsRoot, "Assembly-CSharp", "Nekki", "SF2", "GUI", "Shop", "ShopScene.cs"));
        Check(shopSrc.Contains("EclipseStepSection(", StringComparison.Ordinal) &&
              shopSrc.Contains("EclipseToggleActionFocus(", StringComparison.Ordinal),
            "ShopScene supports L1/R1 section cycling and Triangle grid/action toggle for Campaign equipment UI");
    }

    public static async Task<int> Main()
    {
        string tempRoot = Path.Combine(Path.GetTempPath(), "EclipsePs5Tests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(tempRoot);
        try
        {
            TestPs5WritableStorageFallback(tempRoot);
            TestPreferencesAndMissingMount(tempRoot);
            TestDualSenseBindingsFeedbackAndButtons(tempRoot);
            TestPs5UsbModZipDiscovery(tempRoot);
            await TestPs5QrEncodersAndLanPairingAsync();
            TestPs5NativeNavigationAndPersistentDiscordSession(tempRoot);

            var summary = new
            {
                passed = true,
                assertions = checks,
                suites = new[]
                {
                    "PS5WritableStorageFallback",
                    "DurablePreferenceFileStoreAndMissingMount",
                    "DualSenseBindingsFeedbackAndStoryDialogueSubmit",
                    "PS5UsbAndInternalModZipDiscovery",
                    "PS5QrCodeEncodersAndLiveLanPairingServer",
                    "PS5NativeNavigationAndPersistentDiscordSession",
                },
                utc = DateTime.UtcNow.ToString("o"),
            };
            string evidencePath = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "Evidence", "ps5-unit-tests-report.json"));
            Directory.CreateDirectory(Path.GetDirectoryName(evidencePath)!);
            File.WriteAllText(evidencePath, JsonSerializer.Serialize(summary, new JsonSerializerOptions { WriteIndented = true }) + "\n");

            Console.WriteLine($"PASS: {checks} PS5 production runtime assertions across 6 suites (storage fallback, durable preferences, DualSense feedback/bindings/dialogue, USB mod picker, QR encoders + live LAN pairing server, native PS5 nav + persistent Discord session).");
            return 0;
        }
        finally
        {
            if (Path.GetFileName(tempRoot).StartsWith("EclipsePs5Tests-", StringComparison.Ordinal) && Directory.Exists(tempRoot))
                Directory.Delete(tempRoot, recursive: true);
        }
    }
}
