# College Hoops 2K8 native recompilation beta

[Download the runnable Windows x64 beta](https://github.com/kima1810/CH2K8-recomp/releases/tag/ZMO-beta1-20261106). Choose the **CH2K8-ZMO-beta1-Windows-x64-*.zip** file under **Assets**. GitHub's automatic source archives contain developer files and require compilation.

Extract the full runnable ZIP, open **Launch CH2K8.cmd**, then **Import ISO...** or **Select XEX...** from your extracted USA Xbox 360 disc. The runnable beta includes `ch2k8.exe`, runtime DLLs and native asset tools; it requires no Python or compiler. Supply your own game data. A bare XEX contains code and still needs the disc assets for playing.

## Development on main

Use [BUILDING](BUILDING.md) for Windows prerequisites, preflight and recovery.
**Build from XEX / ISO** runs the source build. **Import ISO** prepares game data.

1. The launcher and PowerShell tools select inputs and manage profiles, staging and [runtime updates](docs/RUNTIME_UPDATES.md).
2. The [port](port/README.md) uses the Xbox manifest and ReXGlue to generate guest C++. The build applies title-specific corrections and links the native runtime. SDK changes live in port/sdk_patches.
3. The runtime boots the guest, handles graphics and dispatches [mod extensions](docs/MODDING.md). Keep original assets separate from staged overrides and back up port/userdata before testing.

For disc layout see [XDVDFS](docs/formats/xdvdfs.md), [split archives](docs/formats/usrdir_archive.md) and [loose assets](docs/formats/loose_assets.md). Consult the [function and hook inventory](docs/symbols/README.md) and [research record](docs/findings/INDEX.md) for evidence behind the implementation.

## Verification

Run `python -m pytest tests` with Python 3.11+ and pytest. Some cases need the Windows tools, built executables or a local disc. Build standalone C++ checks with `cmake -S tests -B out/tests -G Ninja` and `cmake --build out/tests` in a configured compiler shell. Run each built test executable directly. CTest does not register these targets.

Record [cross-PC gameplay checks](BETA_TESTING.md) and [mod acceptance](docs/CHMOD_ACCEPTANCE.md) separately from build and unit test results.

## Crash reports on Windows

The launcher writes a timestamped runtime log to the `logs` directory next to
the game executable. On an unhandled Windows exception or CRT abort, the game
attempts to write a same-named `.dmp` with native thread and module information.
Open it in WinDbg with symbols from the matching build. Use **Export bug report**
for runtime logs, build information, and renderer settings. Add steps to
reproduce and attach the dump separately after reviewing it for process memory
you may wish to keep private.

With the patched source SDK, an invalid indirect guest call also logs the guest
target, link register (caller return address), count register, and stack pointer.
Look up the guest target and return address in the matching Xbox executable in
Ghidra. A forced process kill or a fault before reporter initialization can leave
only a partial runtime log.
