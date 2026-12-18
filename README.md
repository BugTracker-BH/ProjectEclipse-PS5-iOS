# Project Eclipse (PS5 & iOS)

PS5 (FW 13.60) and iOS (arm64) ports of Project Eclipse, plus the build/packaging scripts for both.

Downloads are in [Releases](https://github.com/BugTracker-BH/ProjectEclipse-PS5-iOS/releases).

## PS5 (FW 13.60)
- **Loose homebrew (recommended):** unzip `PPSA88018.zip` to `/data/homebrew/PPSA88018` (or `homebrew/PPSA88018` on USB) and run it with Itemzflow / ShadowMountPlus / etaHEN. Supports in-game updates.
- **FPKG:** extract the `.7z.001`/`.002` parts, put the `.pkg` on USB (root or `etaHEN/pkgs/`), and install via Debug Settings or etaHEN Toolbox.

Build script: `.\PS5Pipeline\BuildPs5Release.ps1 -ReleaseVersion 1.2.4`

## iOS (iOS 16+)
Sideload the `.ipa` from Releases with Sideloadly, AltStore, SideStore, iLoader, or TrollStore.

Build script: `python .\iOSPipeline\RunFullIosPipeline.py --step all`
