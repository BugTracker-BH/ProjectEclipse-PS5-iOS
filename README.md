# Project Eclipse - PS5 & iOS Ports

Official PS5 (firmware 13.60, Title ID `PPSA88018`) and iOS (`arm64`, iOS 16.0+) ports of Project Eclipse (release 1.1.3).

Both ports match PC 1.1.3 for online cross-play and bundle Definitive Edition 128 (`0.85.1`) and Chiaroscuro 2.

## Downloads

Grab the builds from the [Releases](https://github.com/BugTracker-BH/ProjectEclipse-PS5-iOS/releases) page. PS5 and iOS are published as separate releases.

### PS5 (Firmware 13.60)

- **Loose FSELF / ProsperoStore (`PPSA88018.zip`)**: Install directly through ProsperoStore, or extract the `PPSA88018` folder to `/data/homebrew/PPSA88018` (or `/homebrew/PPSA88018` on USB) and launch with Itemzflow, ShadowMountPlus, or etaHEN. On the first launch, the game automatically downloads the art bundles into `/data/ProjectEclipse/UserData/ArtBundles` and runs offline after that.
- **Full Offline Fake PKG (`ProjectEclipse-1.1.3-PS5-13.60-FPKG.7z.001` + `.002`)**: Put both parts in the same folder, extract `.001` with 7-Zip to get the `.pkg`, copy it to USB root or `etaHEN/pkgs/`, and install via Debug Settings or etaHEN / kstuff-ng. Includes all art bundles offline.

Save data, settings, mods, and Discord QR login stay in `/data/ProjectEclipse/UserData`, so updating over an older version keeps your data.

### iOS (iOS 16.0+, `arm64`)

- Download `ProjectEclipse-1.1.3-iOS.ipa` from the **iOS release** (`ios-latest`).
- Sideload it with TrollStore, SideStore, AltStore, Sideloadly, or ESign (the IPA is unsigned).
- On the first launch, the game automatically downloads the art bundles into the app's Documents folder and runs offline after that.

## Notes

- PS5 uses native DualSense navigation across menus, multiplayer, training, and story mode (`R3` toggles cursor fallback in campaign).
- Both ports check for updates in-game (PS5 also supports updates through ProsperoStore).
- This repo only holds the PS5 and iOS build/packaging pipelines (`PS5Pipeline/`, `iOSPipeline/`) and PS5 title metadata (`sce_sys/`). Game source code is kept private.
- Official PS5 and iOS ports of Project Eclipse. Not affiliated with Nekki.
