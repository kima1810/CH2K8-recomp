# CH2K8 Direct3D 12 render-target reuse

## Workload and scope

The initial RenderDoc ROV capture attributed 267.7 of 288.4 ms of summed
action time to indexed draws. The largest timed draw used 21,024 indices
and a rasterizer-ordered pixel shader. Those measurements explain the
historical interest in fixed-function D3D12 render targets. The current
native launcher already uses RTV with bounded draw extents, and the
older ROV results cannot rank costs in that path. See the
[device capture](2026-10-31-remote-renderer-profiling.md) and
[native pause and extent investigation](2026-11-01-native-pause-fix.md).

The performance worktree also includes prior constant-packet, vertex
residency, texture request, pipeline, upload and fence changes. This
experiment builds on that worktree and the same pinned ReXGlue SDK. It
targets the CPU cost of preparing host render targets for repeated
draws from the original game executable and PM4 stream.

Parsing the archived `rtv-extent_capture.rdc` command records showed
38,404 indexed draws and 5,994 non-indexed draws. All recorded index
views used 16-bit indices. Of the indexed draws, 34,535 used one
`R16G16B16A16_UNORM` color target and 1× `D24_UNORM_S8_UINT` with
depth enabled and stencil disabled. The 4× cases accounted for 2,931
indexed draws. The trace attributed indexed draws to 102 distinct
pipeline objects. It also recorded 544 `R8G8B8A8_TYPELESS` 2D resource
creations and 105 BC1, 79 BC3, 54 BC4 and 50 BC5. These are host
resource counts. Guest vertex declaration coverage needs a separate
Xenos fetch trace.

The November 14 command statistics recorded 202,142 optimized Type-0
constant packets and nearly 8.95 million words over 149 seconds.
Existing packet timing attributed 13.4 ms to that decoder over the
whole run. The worktree already covers that common packet path.

## Implementation

The specialization lives in the SDK preparation step and is disabled
by default. D3D12 RTV is the only caller that can request it. Eligibility
requires a rasterizing, clipped 1× draw with color target zero active and
the other color slots inactive. Depth or stencil can be active. The
key includes the surface and target registers, all scissor and viewport
inputs used by the clipped extent estimator, and the EDRAM range-clamp
setting. In the generic update, the individual color lanes contribute
only to determining whether the slot is active. The existing draw
pipeline still consumes the full write mask.

After a successful generic update, an exact repeat can reuse the
current target selection and ownership. It skips reinterpreting target
descriptors, estimating height, looking up host targets and walking the
ownership map. It clears the previous transfer list. The D3D12 wrapper
runs its existing transition and binding logic. New state, MSAA,
MRT, unclipped draws and every other unsupported case run through the
original update. Cache clears, ownership changes and accumulation
resets disqualify a repeat. Resolve commands use the existing resolve path.

The verification mode predicts the repeat and runs the original
update on that same draw. It checks used and accumulated bindings,
new transfers and actual ownership claims. A mismatch logs an error
and invalidates reuse for the lifetime of the cache. ROV and Vulkan select
their existing ReXGlue code paths. The specialization uses the existing
shader, resource upload, texture replacement and mod dispatch infrastructure.

The second switch bypasses the D3D12 draw transfer pass when every
ownership-transfer list is empty. On a normal draw with empty lists,
the pass only resets scratch descriptors. The shortcut performs those
resets directly. Draws with transfers and the resolve-clear caller use
the full pass.

## Reproduce

Build the normal patched SDK and game. Run the existing bounded benchmark
with separate user-data directories using `baseline`, `reuse` and
`verify` for `-RenderTargetReuse`. Verification runs the original update
with additional checking and is excluded from speed comparisons.
Vary `-RenderTargetTransfers baseline` and `-RenderTargetTransfers skip`
independently to measure the empty-pass shortcut.

```powershell
./tools/benchmark_gpu_path.ps1 -Profile d3d12-rtv-extent -RenderTargetReuse reuse -RenderTargetTransfers skip `
    -Executable $game -GameData $assets -UserData $isolatedUserData `
    -ShaderCompilation synchronous -ColdShaderCache -Visible -PresentMon $presentMon
python ./tools/summarize_gpu_run.py $runDirectory --start 120 --end 180
```

The optional PresentMon trace requires Windows ETW access. It is scoped
to the game PID and aligned with the benchmark clock using QPC. Render-target
timings sample every 31st update for both common CPU preparation and the
complete D3D12 target update. The runner saves guest VdSwap intervals
and native readbacks under its ignored output directory. PresentMon measures displayed swap-chain
presents and attributed GPU busy time. The presenter can reuse guest
frames across presents. [PresentMon metrics](https://github.com/GameTechDev/PresentMon/blob/main/README-ConsoleApplication.md)

CH2K8 enters **Demo Mode** without input and reaches a live CPU-controlled
matchup. Team, camera and scene timing varied across launches. The repo
has guest swap timing hooks and a manual capture trigger. This investigation
found no verified hook to force a fixed demo seed, matchup or replay start.
Use demo runs for broad checks. A fixed input stream and a verified guest
frame marker are needed for matched visual, GPU and end-to-end comparisons.

## Results

### Complete D3D12 target update

Three runs of the final DLL used the same host settings and separate
user-data directories. Measurements cover wall seconds 120–180.

| Mode | Mean CPU ns per complete target update | Estimated target CPU ms per elapsed second | Guest frame interval p50 / p95 ms | PresentMon GPU busy ms per second | Displayed presents/s | Display duration p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 239.8 | 21.23 | 16.936 / 33.413 | 571.1 | 28.7 | 100.03 |
| Empty-transfer shortcut | 222.5 | 12.84 | 16.829 / 33.711 | 582.9 | 51.7 | 33.37 |
| Both switches | 137.4 | 10.49 | 16.708 / 18.929 | 608.4 | 238.8 | 14.08 |

The empty-transfer shortcut eliminated the pass on 3.42 million of
3.44 million updates in its isolated run. The difference between the
common preparation timer and the full update timer fell from 78.6 to
47.4 ns per update. With both switches enabled, 3.16 million of
4.55 million updates reused target state and 4.54 million skipped an
empty transfer pass. Mean time per complete target update fell by
42.7% across the baseline and combined runs.

The elapsed CPU estimates also reflect draw-count differences. Desktop
composition and window visibility varied across the traces, and the
attract scenes varied by matchup and camera. The GPU busy and displayed
present data establish a baseline range under this rig. Whole-game GPU
and frame-rate improvements require matched scenes and display conditions.
The presenter can display the same guest image more than once.

### Live checks for repeated target state

On the RX 6650 XT, a same-binary pair used D3D12 RTV with bounded
extents, 1280×720, a 60 Hz guest request and synchronous shader
compilation. The common CPU stage averaged **150.5 ns per update** with
reuse off and **59.3 ns** with reuse on over seconds 120–180. The reuse
run hit **5.77 million of 7.05 million updates (81.9%)**. Estimated time
in that stage fell from 14.47 to 7.02 ms of graphics-thread time per
elapsed second. Earlier same-build runs measured 149–160 ns off and
70–82 ns on. These samples include stopwatch overhead.

The ownership verification run checked **15.48 million repeated
candidates** across the full run and logged zero mismatches. Native
1280×720 readbacks showed live arena play and cutscenes. Demo matchups
and camera angles differed, so this establishes a state-level check and
a visual smoke test. Pixel parity across a complete match, replay and
menu transitions remains open. Both switches stay opt-in.

### Reborn and fallback checks

A separate staged runtime combined the new RTV paths with Reborn's
conditional DDS adapter. The CHMOD ABI 2 Button Style provider
initialized, the mod overlay reached live demo play and the game
closed normally. Both switches were active. The log recorded 10.85
million state reuses and a successful 1280×720 render readback. The
demo used North Texas and Long Beach State. The specific conditional
texture upload and live menu toggle remain open checks.

An explicit D3D12 ROV run with both RTV flags supplied rendered arena
warmups, produced a native readback and exited normally. The RTV
statistics stayed inactive. The Release D3D12 build succeeded, pinned
SDK preparation ran twice, and 58 targeted performance-worktree tests
passed. In the Reborn checkout, 22 CHMOD tests passed and the two
native asset checks passed with the missing pinned texture-cache
inputs added to their temporary fixtures.

### Remaining overhead

A separate instrumented run sampled 44,544 completed draws in the
120–180 second window. The combined vertex residency, topology,
index/draw recording and memexport stage accounted for 42.5% of sampled
draw-path CPU time at 1.19 µs per sampled draw. Primitive processing
and submission setup accounted for 16.1%. Binding updates accounted
for 12.4%, texture requests 10.9%, full render-target updates 9.3%
and pipeline configuration 3.6%. These are sampled host scopes
from one demo. The draw-recording scope includes the work needed to
record native D3D12 commands.

A finer follow-up also sampled 44,544 completed draws. It attributed
1.13 µs per sampled draw to vertex residency alone, 41.5% of the
sampled draw CPU time. Primitive processing took 0.44 µs, and index
binding plus draw recording took 0.038 µs. Vertex residency was the
largest measured remaining compatibility stage in this demo.

Only 490 of the 38,404 indexed bind records in the archived RTV capture
repeated the exact index view within a command list. That limits the
case for caching consecutive index binds. In a separate 7.60 million
draw window, 85.5% required no vertex-range request, 12.9% requested one
range and 1.7% requested two or three. This puts single-range residency
ahead of multi-range scratch allocation for the next investigation.
Track upload bytes, copies, page scans and sparse mapping separately
before attempting to retain CPU-written vertex data across invalidations.
Profile texture residency and descriptor
updates next. Keep PSO state decoding and shader pretranslation tied to
measured warm-draw or cold-pipeline costs.

### Indexed draw recording and shader export residency

The D3D12 path can record an ordinary non-tessellated guest DMA draw as
one deferred record containing the index view, index count and first
index. Its command-stream footprint goes from 56 to 32 bytes. Replay can
share a binding across draws when their indices fit in
the same already mapped 64 KiB tile and have the same index format.
A draw that crosses a tile uses its original byte range. Generic index
binds update the replay state, and every command list starts with empty
state. Index reads, resource barriers and draw order are preserved.

Draws without shader exports bypass export-range collection. Draws with
two to four known export ranges can batch the residency request. Export
draws still use the original UAV ordering, scratch index copies,
invalidation callbacks and CPU readback. An unresolved destination still
requests the whole buffer. Shared-memory shader reads also bypass the
transition call when the buffer already has the required state.

The benchmark switches `-NativeDrawRecording` and `-MemexportResidency`
each accept `reference` or `optimized`. The shared-memory read-state
shortcut and no-export bookkeeping shortcut apply in both modes.

The Release build ran one reference and one optimized held-tipoff pass.
Both verified Duke and North Carolina. In the common eight-second window
starting 5.7 seconds after the hold, process CPU averaged 1.319 versus
1.258 cores. Guest submissions were 477 versus 480, and p99 submission
interval was 24.38 versus 19.97 ms. Separate boots showed different overlay
and crowd frames, so the observed CPU and p99 differences are provisional.
The upload counters recorded zero memexport uploads in this window.
Displayed FPS, exact frame parity and the impact of multi-range shader
exports remain unverified. Both switches retain the reference default.
The runs were `20261208-140059-873-gpu-d3d12-rtv-extent` and
`20261208-140206-051-gpu-d3d12-rtv-extent`.

### Ordinary indexed primitive processing

D3D12 can build the existing primitive result directly for ordinary DMA
triangle and line lists and strips. The path handles both index widths
and checks the guest count, endian and address range. It falls back for
tessellation, shader exports, unusual endian combinations and restart
indices that require conversion. The direct result keeps the original
index request. An index range contained in one validity word can finish
under the existing lock after checking sparse residency and all its bits.
Frame-end validity and CPU/GPU write invalidation retain their usual
behavior.

`-NativePrimitives compare` alternates reference and direct processing
on the held tip-off. It measures graphics-thread CPU time and samples
primitive processing across both modes. In reference phases, eligible
sampled results are also checked field by field against the direct
classifier.

The Release comparison measured 840 D3D12 frames per mode in seconds
33–78 of `20261208-141841-476-gpu-d3d12-rtv-extent`. The native path
handled 19,030 of 19,154 sampled draws (99.4%). No classifier mismatch
was reported in the reference phases.

| Metric | Reference | Native |
| --- | ---: | ---: |
| Sampled primitive processing | 277 ns | 254 ns |
| Graphics-thread CPU time per frame | 6.42 ms | 6.34 ms |
| Median phase guest p99 submission interval | 20.25 ms | 19.45 ms |
| Shared-buffer uploads per frame | 16.97 MB | 16.97 MB |

All 16 readbacks contained rendered output. Sampled cross-mode pairs
differed by 30–41 of 921,600 RGB pixels, with a maximum channel delta
of 4. Same-mode pairs differed by 22–40 pixels, with a maximum delta
of 6. The run did not establish byte-identical readbacks or displayed
FPS. The launcher retains the reference default. Use
`-NativePrimitives optimized` to run the direct path for a full run.

### Steady D3D12 draw preparation

The draw preparation batch uses existing state and caches in four places:

- Known plain state writes use the existing register storage directly.
  Fetch writes accumulate a slot dirty mask alongside their normal
  constant-buffer and texture invalidations.
- A small exact-key cache serves synchronous RTV pipelines using RT0 and
  no tessellation or polygon bias. Shader translations, bound formats
  and the relevant rasterizer, blend and depth state are checked before
  using the existing pipeline handle.
- An unchanged shader pair, fetch dependencies, texture descriptor
  revision and anisotropy can skip sampler and SRV validation. With
  clean constant buffers and bound bindless root parameters the draw can
  skip binding preparation entirely. A heap or root change forces the
  necessary bindings to be recorded.
- Texture upload and guest write checks still run. The resource-state
  walk can be skipped when the mask, tracked state and bindings match in
  the same submission. The first use retains lifetime tracking.
  Three-dimensional texture wrappers keep the existing path. Native DDS
  attachment and retirement update the descriptor revision.

`-DrawReuse compare` uses the held tip-off and existing alternating
phase timing to sample pipeline, texture and binding costs in one run.
`-DrawReuse optimized` selects the batch for a complete benchmark.

The Release comparison measured 840 held-tipoff frames per mode in
seconds 33–78 of `20261208-142803-672-gpu-d3d12-rtv-extent`.

| Metric | Reference | Reuse |
| --- | ---: | ---: |
| Graphics-thread CPU time per frame | 6.25 ms | 5.84 ms |
| Median phase guest p99 submission interval | 24.24 ms | 20.39 ms |
| Sampled pipeline preparation | 73 ns | 51 ns |
| Sampled binding preparation | 216 ns | 185 ns |
| Sampled texture requests | 169 ns | 167 ns |

The reuse path skipped the entire binding call on 7,396 of 19,059
sampled draws. Shared-buffer upload bytes and median local VRAM usage
were essentially unchanged. All 16 readbacks contained rendered output.
Cross-mode pairs varied by 24–39 RGB pixels out of 921,600, with a
maximum channel delta of 3. Same-mode pairs varied by 24–35 pixels
and up to 5 channel levels. Exact parity, displayed FPS and live
mod compatibility remain unverified, so the launcher keeps the
reference default.

Binding preparation still took the most time of the three sampled
scopes. Split its remaining cost between constant uploads and
descriptor rebuilds before tuning it further. Texture timing was
flat, so another pass over the same transition checks has low priority.

### Persistent draw constants

The opt-in D3D12 allocator keeps unchanged constant buffers and bindless
index tables across frames. Dirty register writes still invalidate the
affected float banks. Descriptor and sampler-heap changes invalidate the
tables. Each replaced slot retires behind the current submission fence.
Empty bindings share a zero buffer, and the existing upload pool handles
oversized requests and unavailable slots.

The first `-ConstantBuffers compare` run
(`20261208-143650-651-gpu-d3d12-rtv-extent`) held the draw-reuse batch
enabled in both modes. Frame retention barely changed the number of
uploads or descriptor rebuilds. Existing counters showed about 156,600
float uploads per second in the held scene. The follow-up added a
bounded, byte-exact cache for packed float payloads. It can reuse a GPU
address while in flight because a hit leaves the contents immutable.

| Metric | Pool reference | Persistent buffers and payload reuse |
| --- | ---: | ---: |
| Constant upload MB/frame | 5.76 | 5.22 |
| Constant uploads/frame | 4,350 | 4,030 |
| Descriptor rebuilds/frame | 690 | 690 |
| Sampled binding preparation | 202 ns | 363 ns |
| Graphics-thread CPU ms/frame | 6.34 | 7.18 |
| Median phase guest p99 submission interval | 20.47 ms | 23.25 ms |

The second Release comparison used 840 reference and 960 reuse
frames in seconds 32–77 of `20261208-143958-481-gpu-d3d12-rtv-extent`.
All 16 readbacks contained rendered output. The cache cut uploaded
constant bytes by 9.5%, and CPU time and slow-frame timing regressed.
The launcher keeps the upload-pool reference. This result favors moving
to the measured cost of live geometry uploads over further tuning of
this CPU payload cache.

### Direct packet and RTV preparation

The D3D12 command path can decode a complete contiguous DMA draw without
building the legacy index metadata. It still writes all draw registers
and keeps the existing predication, query behavior and failure reporting.
For non-tessellated, non-exporting auto-indexed triangle and line draws,
it supplies the native primitive result directly.

On RTV, this path uses the verified repeated-ownership shortcut and
can leave matching output-merger targets bound when their resource
states are already correct. Nonmatches use the original target setup.
`-NativeCommandPath compare` alternates the batch in the held demo
without changing the other renderer policies.

The first pass did not show a CPU gain, and no direct linear texture
copies or cancellable reverse transitions were observed in the measured
window. Those experiments were removed before the final comparison.

In Release run `20261208-150806-005-gpu-d3d12-rtv-extent`, the native
phases in seconds 32–77 skipped legacy metadata for 2.76 million DMA
packets, produced 4,800 auto-indexed results directly, and reused 2.76
million already-ready target bindings. Graphics-thread CPU time fell
from 5.77 to 5.62 ms/frame. The median phase guest p99 submission
interval rose from 19.06 to 21.51 ms. Shared-buffer traffic was flat.
All 16 readbacks rendered. Cross-mode differences were 24–45 pixels
out of 921,600 with a maximum channel delta of 4; same-mode pairs
varied by 18–44 pixels and up to 6 channel levels. The experiment
remains independently selectable while exact parity and frame pacing
are unresolved.

## Gamma render-target dump experiments

The clean held-tipoff profile contained 777 compute dispatches totaling
7.838 ms in per-action medians. The 21 highest-timed dispatches each ran
32×45 groups and took 0.055–0.057 ms in that profiling session. Spot checks
across the group identified the `RT Dump k_8_8_8_8_GAMMA 1xMSAA` pipeline.
It reads a native render target, applies the Xbox piecewise gamma curve,
and packs the result into the emulated EDRAM buffer before the resolve copy.

Two Release prototypes were captured from the game and tested with paired
replays. The first selected the same gamma coefficients across RGB without
the three scalar branches. The second selected a separate internal pipeline
only for the exact 16-tile source pitch, replacing unsigned division and
remainder with shifts and masks. A shorter dispatch in the reference used
a four-tile pitch, so the generic shader remains necessary.

| Prototype | Reference dispatch median | Candidate dispatch median | Fidelity |
| --- | ---: | ---: | --- |
| Vector gamma coefficients | 0.06784 ms | 0.06792 ms | 10 MiB EDRAM matched at three checkpoints |
| Fixed 16-tile source pitch | 0.06868 ms | 0.06888 ms | 10 MiB EDRAM matched at four checkpoints |

The vector prototype used the reference capture
`20261205-202757-724-capture-baseline` at events 95191, 107131 and 202901.
The pitch prototype used `20261205-204931-870-capture-baseline` at events
11193, 11719, 23107 and 23636. The latter recording already selected the
pitch variant. Replay injected the original shader as the control for that
one resource, leaving the generic pipelines for other pitches in place.

Both experiments produced exact EDRAM snapshots and flat target dispatch
times on the RX 6650 XT. The backend retains the stock dump implementation.
The replay comparator now accepts `--compute` and requires each supplied
checkpoint to be a dispatch of the same compute shader. It compares the
full nonzero EDRAM buffer before taking paired GPU counters. That enables
further validation on the recorded native workload.

## Direct gamma resolve

The new D3D12 RTV path reads the native 16-bit UNORM gamma render target
and writes the Xbox-tiled 32-bit result into guest shared memory in one
dispatch. It applies the stock piecewise gamma curve and combines the
red/blue exchange and byte reversal into an eight-bit rotate. It bypasses
the intermediate EDRAM dump, read and transitions. The existing resolve
logic still handles shared-memory ownership, texture invalidation, and
post-resolve clears.

The path requires the captured unscaled 1280×720 layout, the same sample and
format flags, and one native gamma render target owning all 16×45 input
tiles. All other layouts use the existing ReXGlue path. The native D3D12
launcher profile enables the guarded resolve by default. Both
`benchmark_gpu_path.ps1` and `capture_gpu_workload.ps1` accept
`-NativeGammaResolve` with the D3D12 RTV profile for standalone diagnostics.

In a controlled comparison using events 95191 and 95198 of the same
held-tipoff capture, a fused replay prototype supplied the exact 921,600
packed pixels written by the two stock passes. The measured median GPU time
on the RX 6650 XT was **0.03732 ms fused**, compared with **0.05284 ms** for
both stock passes, a **29.4% reduction for this resolve**. This comparison
uses five paired trials after one warm-up. The replay prototype writes
the tiled values into a scratch UAV for the isolated comparison.

The Release runtime recorded the new dispatch in
`20261206-155954-620-capture-baseline` and captured the rendered tip-off.
A separate verifier recomputed the tiled output from the captured source
texture for live dispatches 11242, 23140 and 35079. Each dispatch matched
all 921,600 output pixels. Their median GPU times were 0.03648, 0.03720
and 0.03684 ms, respectively.

A same-build stock and fused live pair reached the held tipoff and recorded
matching XYZ positions for all ten players. The fused run logged at least
2,817 direct resolves. The first readbacks differed by 297,714 RGB pixels,
so these independent boots do not establish full-frame parity or a
whole-game speedup.

For full-frame comparison within one boot, `benchmark_gpu_path.ps1
-Profile d3d12-rtv-extent -CompareGammaResolve` alternates the two paths
every 120 D3D12 frames and records presenter readbacks away from the
transition. Run `summarize_gpu_run.py` on the result to show stock/direct
and same-mode RGB comparisons.

In run `20261207-125350-372-gpu-d3d12-rtv-extent`, 11 stock and 11 direct
readbacks passed the timing filter after the held tip-off. The 21 cross-mode
pairs differed by 20–42 of 921,600 RGB pixels and at most two channel levels.
The 20 same-mode controls differed by 24–48 pixels and at most three levels.
The cross-mode variation stayed within the same-session readback drift.
The final build repeated the comparison in
`20261207-125856-610-gpu-d3d12-rtv-extent`. Its 18 cross-mode pairs differed
by 22–40 pixels, with a peak of three levels. Its 17 same-mode pairs
differed by 22–46 pixels, also with a peak of three levels.
Separate releases produced arena readbacks using the direct resolve with
bindless descriptors disabled and using the stock path with 8-bit gamma
targets or ROV. The tested frame comparisons cover the held tip-off.

The comparison tool also accepts `--compute-uav=offset:length`. It resolves
the single bound compute buffer UAV, verifies an observable write in the
control range, then checks that the replacement produced the same bytes.
As a control, simplifying only the copy shader for the same layout left
three 4 MiB destination ranges byte-identical. Its individual dispatch
medians were essentially stable, between 0.01348 and 0.01380 ms stock and
0.01376 and 0.01404 ms specialized.

The checked-in shader bytecode is generated from
`port/sdk_patches/native_gamma_resolve.hlsl` with
`fxc /T cs_5_1 /E main /O3`.
