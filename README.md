# Project Eclipse - PS5 Build

PS5 homebrew port of Project Eclipse (release 1.1.3, Title ID `PPSA88018`) for jailbroken PS5 consoles on firmware 13.60.

Cross-play works with PC 1.1.3 players. Definitive Edition 128 (`0.85.1`) and Chiaroscuro 2 are bundled.

## Download and Install

Both builds are available on the [Releases](https://github.com/BugTracker-BH/ProjectEclipse---PS5-build/releases) page.

### Option 1: Loose FSELF (`PPSA88018.zip` / ProsperoStore)

1. Download `PPSA88018.zip` from the latest release (or install it directly from ProsperoStore).
2. Extract it so you have the `PPSA88018` folder and copy it to `/data/homebrew/PPSA88018` on your PS5 (or `/homebrew/PPSA88018` on USB).
3. Launch it with Itemzflow, ShadowMountPlus, or etaHEN.
4. On the first launch, the game downloads the art bundles automatically into `/data/ProjectEclipse/UserData/ArtBundles`. After that, it boots offline normally.

### Option 2: Full Offline Fake PKG (`.pkg`)

1. Download both `ProjectEclipse-1.1.3-PS5-13.60-FPKG.7z.001` and `.002` into the same folder, then extract `.001` with 7-Zip to get `IV0000-PPSA88018_00-ECLIPSE000000000-A01000000-V0100.pkg`.
2. Copy the `.pkg` to the root of a USB drive (or `etaHEN/pkgs/`).
3. Install it through Debug Settings > Package Installer or etaHEN / kstuff-ng. This build includes all art bundles offline.

Save data, settings, mods, and Discord QR login stay in `/data/ProjectEclipse/UserData`, so updating over an older version keeps everything.

## Notes

- Native DualSense controller navigation works across menus, multiplayer, training, and story mode (press `R3` in campaign if you ever need the cursor fallback).
- The game checks for newer PS5 releases in-game and supports updates through ProsperoStore.
- This repository holds the PS5 build/packaging pipeline (`PS5Pipeline/`) and title metadata (`sce_sys/`). Game source code is kept private.
- Unofficial fan port of Project Eclipse. Not affiliated with Nekki.
