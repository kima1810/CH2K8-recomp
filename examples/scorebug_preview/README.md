# CH2K8 gameplay mods DLL

The [Xbox function inventory](../../docs/symbols/README.md#provider-bindings) lists the guest hooks and calls. Build `ch2k8-gameplay-mods.dll` locally. Leave `experimental_portal` disabled on existing saves.

The ESPN and USA Sports scorebugs use two pieces. The CHMOD ABI 2 DLL applies in-memory hooks to the tested ZMO-beta1 runtime, and the generated asset overlay supplies the two converted scenes. The game executable and original asset root stay untouched.

Build against the ReXGlue SDK and generated headers used for the target runtime. The DLL is bound to the SHA-256 of that exact executable because the hooks use the retail guest function addresses and layout.

```powershell
cmake -S examples/scorebug_preview -B out/scorebug-dll -G Ninja `
  "-DCMAKE_PREFIX_PATH=$rexSdk" `
  "-DSCOREBUG_EXECUTABLE=$cleanExe" `
  "-DSCOREBUG_GENERATED_DIR=$generatedHeaders"
cmake --build out/scorebug-dll
```

The target link map defaults to the executable path with `.map` appended. CMake rejects a link map containing the old compiled-in prototype. MinHook is pinned and linked into the DLL.

Prepare the D3D12 offset-preserving preview overlay with the converted scenes and the asset cache for the selected mods. Keep the saved launch settings and their original CHMOD configuration available. The launch script stages the DLL through the existing CHMOD ABI 2 loader and preserves the selected extensions and save profile.

```powershell
pwsh -File tools/scorebugs/Launch-ScorebugPreview.ps1 `
  -OverlayRoot $overlay -ProviderDll $scorebugDll -Executable $cleanExe `
  -LaunchSettings $savedLaunch -Style ESPN -AllowNativeCode -PrepareOnly
```

Remove `-PrepareOnly` to start the game. Use `-Style` to override the saved style for that launch. The Scorebug item becomes available after reopening Presentation and changes the style on the next match load. Its selection is saved in the active user profile.

## Match rules

Place `chmod-match-rules.json` in a test user profile, the path passed as `--user_data_root`:

```json
{"version": 1, "shot_clock_seconds": 30, "three_point_distance_inches": 265.75, "bigs_use_ballhandling": true}
```

To prepare a test with the original assets and renderer, use a saved CHMOD
launch configuration for that profile and omit `-OverlayRoot`:

```powershell
pwsh -File tools/scorebugs/Launch-ScorebugPreview.ps1 `
  -ProviderDll $scorebugDll -Executable $cleanExe -LaunchSettings $savedLaunch `
  -AllowNativeCode -PrepareOnly
```

The preparation command stages a hash-checked DLL and prints the launch
arguments. For gameplay acceptance, run the same command without
`-PrepareOnly`. The DLL reads the choices at startup. Omit a field to
keep that rule stock. For the stock comparison, launch with the original
saved configuration and no shared DLL.

- `shot_clock_seconds` accepts whole seconds from 1 through 99. It replaces the standard 35-second duration at initialization, including the stock reset values. Offensive rebounds still use the native reset policy. See the [shot-clock findings](../../docs/findings/2026-11-21-match-rule-clock.md).
- `three_point_distance_inches` accepts 1 through 300 inches, including fractions. It sets both the arc radius and the straight corner offset to the same distance. On narrow courts the DLL limits the line to two feet inside each sideline. The scoring boundary changes in memory. Court paint comes from the arena's artwork and needs a matching overlay. See the [three-point findings](../../docs/findings/2026-11-21-three-point-distance.md).
- `bigs_use_ballhandling` lets players assigned the stock position-only dribble tier use the standard ballhandling threshold. Enable with `true`.

## Legacy transfer rules

Use a separate Legacy test profile and place `chmod-legacy-transfers.json` in
its user data root. The same prepare command stages either rules file.

```json
{"version": 1, "frequency": "more", "unhappiness": "stock", "immediate_eligibility": true}
```

- `frequency` accepts `stock`, `more`, `much_more`, `maximum`,
  `maximum_loose`, or `extreme`. These adjust the chance and value gates
  for eligible candidates. The native queue still holds up to 400 players.
- `unhappiness` accepts `stock`, `more` (0.65), or `much_more` (1.0).
- `immediate_eligibility` applies when the native transfer finalizer adds
  a player to a destination school. Existing eligibility statuses in saved
  rosters are outside that event.

Omitted fields use stock behavior. These settings are read at launch and
the game saves their effects through its ordinary Legacy save path. Test
with an isolated copy of a Legacy save. See the
[Xbox transfer findings](../../docs/RPCS3_PORT_PLAN.md#xbox-transfer-pipeline)
for the implementation boundary.

## Legacy generated recruits

Place `chmod-legacy-recruiting.json` in the test profile and prepare the
launch with the shared DLL.

```json
{"version": 1, "international_tier": "elite", "center_height": "taller", "taller_guards_and_wings": true}
```

- `international_tier` accepts `stock`, `uncapped`, or `elite`. Elite raises
  an international recruit's tier to at least 3.
- `center_height` accepts `stock`, `taller` (81–88 inches), or `much_taller`
  (83–90 inches) before the game's class adjustment.
- `taller_guards_and_wings` applies base ranges of 70–78 for point guards,
  73–80 for shooting guards, and 76–82 for small forwards.
- `skilled_bigs` remaps the native rolls for mid-range, three-point, free throw,
  ballhandling, and shoot-off-dribble ratings for generated power forwards
  and centers. Set it to `true` to apply the revised ranges.
- `protect_player_slots` skips a free-pool return while any school still lists
  that player. Set it to `true` to enable the guard.
- `freshmen_declare_early` uses the Xbox junior draft cutoff tables for freshmen
  when early departures are enabled. The native cutoffs change from 5/15 to
  20/40. Set it to `true` to enable the rule.

Omitted fields use stock behavior. The height, rating and international
settings apply at recruit generation.
