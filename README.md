# Project Eclipse (PS5 & iOS)

Official PS5 (13.60, `PPSA88018`) and iOS (16.0+) ports of Project Eclipse. Cross-play works with matching PC/Android versions, with DE128 and Chiaroscuro 2 bundled.

Downloads are in [Releases](https://github.com/BugTracker-BH/ProjectEclipse-PS5-iOS/releases).

## PS5 (1.2.3)

- `PPSA88018.zip` (loose FSELF / ProsperoStore): unzip `PPSA88018` into `/data/homebrew/PPSA88018` (or `/homebrew/PPSA88018` on USB) and launch with Itemzflow, ShadowMountPlus, or etaHEN. Art bundles (1.31 GB) download automatically on first boot into `/data/ProjectEclipse/UserData/ArtBundles` (updating from an older build only downloads what changed). Starting with 1.2.3, loose homebrew installs pop up new updates on launch and update themselves in-game in 1 click.
- `FPKG.7z.001` + `.002` (offline `.pkg`): extract `.001` with 7-Zip, put the `.pkg` on a USB (root or `etaHEN/pkgs/`), and install via Debug Settings or etaHEN / kstuff-ng. All art is already inside so no first-boot download needed.

Saves, settings, mods, and Discord login live in `/data/ProjectEclipse/UserData`, so updating won't wipe anything. Controller nav works everywhere (press `R3` in story mode if you need the cursor). PS5 ships pre-configured with low-latency defaults (15% stick deadzone, 15% hair-trigger L2/R2 roll shortcuts, horizontal throw snap, and 1-frame render queue), all adjustable under Options > Controller > DualSense & latency.

## iOS

Download the latest `.ipa` from the `ios-latest` release and sideload it with TrollStore, SideStore, AltStore, iloader, Sideloadly, or ESign (it's unsigned). Art bundles download automatically on first launch.

## Repo stuff

Just the build scripts (`PS5Pipeline/`, `iOSPipeline/`) and PS5 `sce_sys/` files live here. Source code stays private. Not affiliated with Nekki.
