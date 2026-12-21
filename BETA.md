# College Hoops 2K8 — ZMO beta 1

Download the **runnable Windows ZIP under Assets** from [the beta release](https://github.com/kima1810/CH2K8-recomp/releases/tag/ZMO-beta1-20261106). GitHub's automatic **Source code (zip)** is a developer checkout; it contains no `ch2k8.exe` and cannot launch until compiled.

## Install and play (Windows x64)

1. Extract the entire beta ZIP into a folder you can write to, such as Documents/CH2K8. Avoid Program Files. Keep the executable, DLLs and tools together.
2. Supply your own USA Xbox 360 game data. No game files are included in the beta download.
3. Double-click **Launch CH2K8.cmd**. For an ISO, click **Import ISO...**, select the ISO, then choose a parent folder for the new installation. The launcher creates `<ISO name>-assets`, extracts editable loose resources, and selects it when finished. Allow several minutes and enough free space for decoded assets. Progress and cancellation are available; the original ISO is unchanged. Existing destinations are never overwritten. Later launches reuse the extracted folder. If you already have a game folder containing `default.xex`, use **Browse...** instead. Click **Check setup**, then **Launch game**.
4. Start with Direct3D 12, Automatic, 1280x720, 60 Hz, Windowed. Increase resolution or choose borderless after checking gameplay. Accurate Xbox blending is the slower compatibility option. Vulkan remains experimental; folder asset replacements require D3D12.

The complete beta ZIP includes standalone native asset tools, required Microsoft C++ runtime DLLs, and pinned SDL controller mappings. The launcher, ISO importer, asset preparation and package verifier do not ship or invoke Python. Testers do not need to install Python, Visual Studio, a compiler or SDK, and no download is needed at first launch. Folder edits are validated/prepared before launch. The binary target is Windows 10/11 x64 on Intel/AMD CPUs with SSE4.1 and a D3D12-capable GPU/driver; ARM, 32-bit Windows, Linux and macOS are outside this beta. The importer checks the original USA executable hash, archive part extents and minimum free space before extracting. Other games/revisions are refused. Decoded assets can require more than the initial space estimate. The ISO is converted into the loose folder system, rather than mounted directly. Failed or cancelled imports discard their temporary extraction and leave existing installations untouched. Import logs are saved in `port/userdata/imports`.

Command-line import is also available from the beta folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools/launch_ch2k8.ps1 -ImportIso "D:\Games\College Hoops 2K8.iso" -InstallDirectory "D:\Games\CH2K8-assets"
```

Add `-Launch` to start the game after a successful import. You can also use `ch2k8_tools.exe import "PATH/TO/GAME.iso" "PATH/TO/NEW FOLDER"`; existing destinations are refused.

Settings and saves stay in `port/userdata` beside the launcher. **Saves / settings** opens that folder; back it up before updating. Extract updates to a new folder, then copy your userdata into the same location. Keep game data separately and select it again. Remove the beta folder to uninstall after backing up saves; your separately stored game data remains available.

CH2K8 prepares previously seen shaders and graphics pipelines at startup. The cache is stored under `%LOCALAPPDATA%\CH2K8\Cache\Pipelines` and is shared by compatible copies and updates. A new arena or effect can still pause briefly while its pipeline compiles. Direct3D 12 Automatic uses native render targets and bounded draw extents, and retains draws that need a new pipeline.

If launch fails, use **Check setup** and confirm the complete ZIP was extracted. **Open logs** opens the selected runtime's logs folder. Click **Export bug report** to create a ZIP with version and runtime hashes, hardware/driver information, selected options, preflight results and recent log tails. Common paths are redacted, but review the ZIP before sharing and add reproduction steps. See **BETA_TESTING.md** for the cross-PC test matrix. No report is uploaded automatically. Exit the game before changing runtime files.

## Beta scope

This is an experimental native recompilation. Menu boot and live gameplay have been observed; full-game completion and Legacy are untested. Direct folder resources, growing rosters, native audio replacement and additional texture layouts still need manual in-game acceptance. See `port/README.md` and `docs/formats/loose_assets.md` in the source repository for evidence and limits.

## Building from source

Use the [Windows build guide](https://github.com/kima1810/CH2K8-recomp/blob/main/BUILDING.md) for source builds, diagnostics and release packaging.
