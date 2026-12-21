# Working on CH2K8

Use main as the baseline. Target Windows x64 and the supported USA Xbox 360 XEX.
PS3 and PC research can suggest hypotheses. Verify them against the Xbox build.

- Follow [BUILDING](BUILDING.md) for prerequisites and [port](port/README.md) for runtime details. Edit the manifest, codegen inputs or SDK patches, never generated output.
- Keep ref/ read-only. Use work/ for private inputs and out/ for builds. Keep game data, keys, saves, generated code, dumps and binaries out of Git.
- Preserve existing saves and package contracts. Start with [modding](docs/MODDING.md) and [symbols](docs/symbols/README.md). Keep content projects separate.
- Run targeted tests, then `python -m pytest tests`. Check [beta scenarios](BETA_TESTING.md) for runtime changes and [CHMOD acceptance](docs/CHMOD_ACCEPTANCE.md) for mods. Report skipped checks and the build tested.
- Specify byte order and test byte-identical round trips for formats. Record platform, build, evidence and uncertainty in [findings](docs/findings/INDEX.md). Index each report once. Update current specs when evidence changes.
