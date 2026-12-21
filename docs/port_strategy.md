# Historical port decision, October 2026

See [current architecture](../README.md#development-on-main) and [build instructions](../BUILDING.md). The [archive round trip](formats/usrdir_archive.md#xbox-360-variant-confirmed) resolved the original format uncertainty.

## Why the 360 and not the PS3

| | Xbox 360 (XEX) | PS3 (EBOOT) |
|---|---|---|
| Recompiler | XenonRecomp / ReXGlue are mature, with 50+ shipped ports | ps3recomp is early, with few or no finished ports |
| Second ISA | None. All game code runs on the PPC cores | SPU jobs (likely audio, animation, decompression) must be recompiled separately or rewritten |
| Graphics | Xenos is close to D3D9. XenosRecomp (shaders → HLSL) and ReGPU (D3D12) exist | RSX/libgcm plus compiled Cg, with no existing translation layer |
| Similar games done | NHL Legacy, NHL 14, WWE SvR 2007–2011, Skate 1/2, Tony Hawk's Project 8 | Effectively none |
| Asset formats | Big-endian, same 2K/VC IFF family [LIKELY] | Big-endian, IFF family [CONFIRMED] |

## Decisions log
- 2026-10-31: the user confirms the native build boots into the menu. Gameplay remains untested; exhibition, Dynasty, and save/load validation are still open. See [the menu-boot finding](findings/2026-10-31-menu-boot.md).
- 2026-10-30: recovered five full inline jump tables and explicit function bounds from the retail XEX; generation now has zero `REX_FATAL` sites. First native compile/link succeeded; added a reproducible correction for the pinned SDK's invalid `vupkd3d128` shifts and numeric regression tests.
- 2026-10-22: `port/` skeleton set up on the SvR 2008 layout. First ReXGlue codegen succeeded (53,803 functions) after adding 8 function starts. See [the codegen findings](findings/2026-10-22-rexglue-first-codegen.md).
- 2026-10-22: received the 360 ISO. Its asset container matches the PS3's, so Phase 1 work runs on 360 data directly.
- 2026-10-22: the code target is the Xbox 360 XEX via static recompilation (XenonRecomp/ReXGlue). The PS3 path is shelved for code, and the PS3 dump stays the asset reference.
