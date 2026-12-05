# Project Eclipse (PS5 & iOS)

Official PS5 (13.60, `PPSA88018`) and iOS (16.0+) ports of Project Eclipse 1.1.3. Cross-play works with PC 1.1.3, and DE128 (`0.85.1`) + Chiaroscuro 2 come bundled.

Downloads are in [Releases](https://github.com/BugTracker-BH/ProjectEclipse-PS5-iOS/releases).

## PS5

- `PPSA88018.zip` (ProsperoStore / loose FSELF): install from ProsperoStore, or unzip `PPSA88018` into `/data/homebrew/PPSA88018` (or `/homebrew/PPSA88018` on USB) and launch with Itemzflow, ShadowMountPlus, or etaHEN. Art bundles download automatically on first boot into `/data/ProjectEclipse/UserData/ArtBundles`.
- `FPKG.7z.001` + `.002` (offline `.pkg`): extract `.001` with 7-Zip, put the `.pkg` on a USB (root or `etaHEN/pkgs/`), and install via Debug Settings or etaHEN / kstuff-ng. All art is already inside so no first-boot download needed.

Saves, settings, mods, and Discord login live in `/data/ProjectEclipse/UserData`, so updating won't wipe anything. Controller nav works everywhere (press `R3` in story mode if you need the cursor).

## iOS

Download `ProjectEclipse-1.1.3-iOS.ipa` from the `ios-latest` release and sideload it with TrollStore, SideStore, AltStore, Sideloadly, or ESign (it's unsigned). Art bundles download automatically on first launch.

## Repo stuff

Just the build scripts (`PS5Pipeline/`, `iOSPipeline/`) and PS5 `sce_sys/` files live here. Source code stays private. Not affiliated with Nekki.
