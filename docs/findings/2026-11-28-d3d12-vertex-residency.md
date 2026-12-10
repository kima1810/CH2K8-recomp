# D3D12 single-range vertex residency and upload costs

## Measurements

Two Release probes used the RX 6650 XT at 1280×720, D3D12 RTV with
bounded draw extents, the original game and an isolated profile. The
instrumentation sampled CPU wall time on the graphics thread. Results
cover seconds 120–180 of the autonomous demo.

| Scope | Samples | Sparse residency check | Page scan and lock | Upload stage |
| --- | ---: | ---: | ---: | ---: |
| All single-range requests | 122,880 | 29 ns | 232 ns | 507 ns |
| Single-range requests from vertex residency | 17,408 | — | 229 ns | 2,919 ns |

For vertex residency, 9,369 sampled requests scheduled uploads.
The upload-stage counters used separate bin boundaries and covered
9,216 batches. Those batches averaged 4.13 µs for the
guest-to-upload-buffer copy, 0.94 µs for
validity updates and write-watch setup, 0.046 µs for upload-buffer
allocation and 0.065 µs for command recording. The stopwatch adds
overhead to short phases. The same run logged a median **861 MB and
17,797 shared-buffer copy commands per one-second bin** across all
shared-memory consumers. This puts upload volume ahead of optimizing
the sparse map lookup or allocating scratch space for rare multi-range
requests.

Across all single-range requests, 98.1% fit within one validity word
and 90.3% were resident. The vertex-only sample had a different mix:
53.8% of requests triggered an upload. The aggregate request hit rate
is therefore a poor proxy for vertex residency.

## Narrower speculative invalidation experiment

A CPU write invalidates every touched host page. ReXGlue can
also invalidate neighboring pages and drop their write watches,
up to the existing 64-page validity-word boundary, to amortize
subsequent write faults. It stops at GPU-written neighbors.

The experimental D3D12 setting limits only this speculative expansion
to an aligned window. The actual write, the GPU-written bounds and
the exact-invalidation caller keep their existing semantics. The
resulting range determines both the shared-memory validity bits and
the existing watch notifications. Smaller windows trade fewer
speculative uploads against potentially more write faults. The
default remains 64 host pages.

Use separate user-data folders when repeating the experiment. The
benchmark selector accepts `1`, `4`, `16` or `64` host pages.

```powershell
./tools/benchmark_gpu_path.ps1 -Profile d3d12-rtv-extent -SharedInvalidationPages 16 `
    -Executable $game -GameData $assets -UserData $isolatedUserData `
    -ShaderCompilation synchronous -ColdShaderCache -GpuStats -Visible
python ./tools/summarize_gpu_run.py $runDirectory --start 120 --end 180
```

The demo can change matchup and camera across launches. Guest frame
intervals, GPU busy measurements and displayed presents are
observations from those workloads. A fixed match and camera are needed
for pixel and end-to-end timing comparisons.

## Same-build 64–16–16–64 results

The four runs used the same instrumented build, 1280×720 D3D12 RTV,
synchronous shader compilation and isolated user-data directories.
The measured window was seconds 120–180. Shared-buffer telemetry
includes geometry, index and texture consumers.

| Window | Median MB per roughly one-second bin | Median copies per bin | Vertex copy per uploading request | Upload stage per sampled vertex request | Guest interval p50 / p95 | Process CPU cores |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 pages A | 998.7 | 18,515 | 4.93 µs | 2.51 µs | 16.63 / 18.37 ms | 2.25 |
| 16 pages A | 747.3 | 17,251 | 2.97 µs | 2.01 µs | 16.76 / 19.31 ms | 2.04 |
| 16 pages B | 855.6 | 18,828 | 4.04 µs | 2.66 µs | 16.74 / 19.75 ms | 2.17 |
| 64 pages B | 854.8 | 18,871 | 3.25 µs | 2.14 µs | 16.68 / 18.19 ms | 2.15 |

The mean of the two run-level traffic medians fell from 926.7 to
801.4 MB per bin, a 13.5% reduction. The mean sampled copy cost per
uploading vertex request fell from 4.09 to 3.50 µs. The complete
upload stage per sampled vertex request was effectively flat at
2.33 versus 2.34 µs. Guest p95 did not improve in these runs.
PresentMon opened the four process-scoped traces but produced no
CSV rows, leaving displayed FPS and GPU time unavailable.

## Validation and remaining work

The Release GPU DLL built successfully, and SDK preparation was
idempotent. The 60 targeted tests passed. A C++ regression test executes
the patched callback in 32,000 deterministic cases across four widths.
It checks the returned byte range, notifications, validity bits and
GPU-written bits against a scalar reference. The cases include exact
invalidation and writes spanning the 64-page validity-word boundary.

An uninstrumented Release smoke run enabled the 16-page window and
both previous RTV shortcuts. It recorded 3.79 million target-state
reuses, 5.39 million empty transfer passes skipped and two nonblack
native readbacks. In the instrumented series, the second 16-page run
produced one all-black late readback during continued guest submissions.
In a follow-up, the uninstrumented Release build captured nine frames
at each width, every five seconds from runtime seconds 140 through
180. All 18 were nonblack. The original black frame remains unexplained
and the follow-up does not establish matched-scene pixel parity.

Track host write-fault counts and actual changed bytes per upload in a
fixed match before revisiting the default. The measured upload traffic
comes from all shared-buffer consumers, and the current experiment
leaves the 64-page default in place.

## Held-tipoff upload reuse experiment

The fixed North Carolina at Duke benchmark adds per-consumer upload counters.
Attribution describes the request that triggered each transfer, including
all host pages brought into residency for that request. It does not tell
which consumer will read every byte on a shared page later. The new counters
also record bytes retained after an exact comparison with the earlier upload.

An initial off–on–on–off sequence used the same Release build on the RX 6650
XT at 1280×720 with D3D12 RTV, synchronous shader compilation and the empty
transfer shortcut enabled. Both stock teams and the held tipoff were verified
in all four launches. Each produced two nonblack readbacks.

| Snapshot cache | Median uploaded MB per bin | Median copy commands per bin | Guest interval p99 | Mean process CPU cores |
| --- | ---: | ---: | ---: | ---: |
| Off A | 1,018 | 17,037 | 20.26 ms | 1.33 |
| On A | 725 | 21,191 | 24.25 ms | 1.28 |
| On B | 667 | 19,520 | 24.29 ms | 1.25 |
| Off B | 1,018 | 17,099 | 21.40 ms | 1.29 |

The snapshot runs transferred 29–34% fewer bytes, recorded 14–24% more
copy commands and had longer guest p99 intervals. Local peak DXGI usage
stayed between 1,259 and 1,265 MB. The captures represent separate launches
with the fixed camera and held tick. Player poses and overlays can vary, and
displayed frames were not measured. This leaves the upload strategy disabled
by default.

The coalesced experiment checks byte-identical leading pages under the same
write-watch rules. After a miss, it uploads the rest of that range in
contiguous chunks, using the existing staging allocator. This avoids the
extra copy commands introduced by skipping individual interior pages.
Select it with `-SharedUploadReuse coalesced`. The existing `off` and `on`
settings remain available as controls.

In the instrumented reference, vertex requests caused 933 MB of the 1,016 MB
in the median bin. Index requests caused 56 MB and 7,631 of 17,064 copies.
Texture requests accounted for the rest in that measurement window. The
per-consumer byte and copy totals matched the aggregate in every reported bin.

| Attributed run | Median uploaded MB per bin | Median copy commands per bin | Guest interval p99 | Mean process CPU cores |
| --- | ---: | ---: | ---: | ---: |
| Off | 1,016 | 17,064 | 24.10 ms | 1.25 |
| Coalesced A | 949 | 15,187 | 24.43 ms | 1.35 |
| On | 716 | 20,100 | 25.52 ms | 1.35 |
| Coalesced B | 953 | 14,923 | 25.05 ms | 1.40 |

Coalescing saved 6–7% of upload bytes and 11–13% of copy commands in these
runs. Neither run improved guest p99 or average process CPU usage. Most of
the reduction in copy commands came from index requests. Broad reuse saved
roughly 267 MB of vertex uploads per bin while issuing roughly 5,100 more
vertex copies. These results support testing index reuse independently.

`-SharedUploadReuse index` only captures and matches pages requested for
guest indices. Other requests keep the normal memcpy path and discard index
snapshot tags for any overlapping pages before replacing the shared GPU
bytes. GPU writes also discard affected tags. This mode is independently
selectable for benchmarking.

| Same-build run | Index MB per bin | Index copies per bin | Total copies per bin | Guest interval p99 | Mean process CPU cores | Peak local DXGI |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Off | 56.27 | 7,645 | 17,068 | 24.13 ms | 1.28 | 1,259 MB |
| Index A | 3.78 | 923 | 10,370 | 22.14 ms | 1.33 | 1,277 MB |
| Index B | 3.77 | 921 | 9,981 | 24.77 ms | 1.25 | 1,264 MB |

Run directories were `20261205-155004-702-gpu-d3d12-rtv-extent`,
`20261205-155101-324-gpu-d3d12-rtv-extent` and
`20261205-155157-082-gpu-d3d12-rtv-extent`. Index reuse removed roughly 88%
of index copies and 39–42% of all shared-buffer copy commands. It retained
about 53 MB of byte-identical index data per bin. No vertex, texture, resolve
or memexport reuse was reported. All six readbacks show the intended court,
teams and camera. The poses differ between launches. CPU usage and guest p99
moved in both directions, and peak local DXGI usage did not fall. The index
path remains experimental pending same-workload timing and fidelity checks.

## Within-launch index comparison

`-SharedUploadReuse index-compare` alternates the reference and index-only
paths every 180 D3D12 frames in one held tipoff. It discards the first 60
frames of each phase, clears snapshot tags on return to the reference, and
samples one of every 13 index upload requests. The summary includes only
complete measurement phases after the hold. The estimate scales sampled
graphics-thread wall time to the number of index upload requests. It covers
the upload routine and excludes request handling before that routine and any
subsequent GPU execution.

| Same-launch metric | Run A reference | Run A index | Run B reference | Run B index |
| --- | ---: | ---: | ---: | ---: |
| Index copies per D3D12 frame | 127.63 | 16.04 | 127.71 | 16.07 |
| Index upload MB per D3D12 frame | 0.940 | 0.066 | 0.940 | 0.066 |
| Estimated index upload thread ms per D3D12 frame | 0.156 | 0.215 | 0.152 | 0.207 |
| Median phase guest submission p99 | 25.34 ms | 23.28 ms | 23.33 ms | 23.31 ms |

Run A measured 840 frames per mode. Run B measured 960 reference frames and
840 index frames. The cache removed 87% of the index copies and increased
sampled CPU upload work by about 0.055–0.059 ms per frame in both runs. A
guest p99 improvement appeared in one run. Displayed frame and GPU execution
times remain unmeasured. The cache stays experimental.

At 1280×720, adjacent cross-mode readbacks in Run A differed in 22–65 of
2,764,800 RGB channel values by at most four levels. Same-mode controls
varied in 31–54 values by at most three levels. Run B measured 4–18 changed
channel values across modes and 7–16 within a mode. Both varied by at most
two levels. The fixed camera and held tick yielded much closer comparisons
within each launch. These captures did not produce byte-identical full
frames, including when comparing the same mode with itself.

Run directories were `20261205-155646-374-gpu-d3d12-rtv-extent` and
`20261205-155834-652-gpu-d3d12-rtv-extent`. The second run used the benchmark's
current four-second initial readback delay and ten captures. No changes were
made to the regular launcher defaults for this experiment.

## Write-combined vertex staging

The next experiment targets the CPU copy into the D3D12 upload heap. Aligned
vertex staging writes can use x64 non-temporal stores. The graphics thread
fences those stores immediately before submitting the command list, so the
GPU sees the completed upload. Ineligible copies and other upload sources
use the existing path. Page validity, upload sizes and GPU copy commands
follow the same rules in both modes.

`-VertexUploadCopy compare` alternates the stock and streaming paths every
180 D3D12 frames in the same held North Carolina at Duke tip-off. It discards
60 frames per phase and times about one in 32 eligible copies. Run
`tools/summarize_gpu_run.py` on the output directory to compare complete
phases. The estimated copy cost measures the CPU copy itself and excludes
the submission fence. Guest intervals include the whole workload through
submission.

| Same-boot comparison | Stock copy CPU ms/frame | Streaming copy CPU ms/frame | Stock guest p99 | Streaming guest p99 |
| --- | ---: | ---: | ---: | ---: |
| SSE2 A | 1.323 | 1.311 | 25.23 ms | 23.06 ms |
| SSE2 B | 1.359 | 1.239 | 26.25 ms | 26.58 ms |
| AVX2 trial | 1.279 | 1.211 | 23.80 ms | 27.31 ms |
| Retained SSE2 | 1.278 | 1.226 | 28.18 ms | 29.06 ms |

The two initial SSE2 estimates normalize by sampled copy count. The AVX2 trial
and current comparison tool normalize by sampled bytes. Both paths moved
about 15.6 MB of vertex staging data in 155 eligible copies per D3D12 frame.
The savings at the copy site were small, and guest p99 moved in both
directions. The retained SSE2 path is benchmark-only. The launcher continues
to use ordinary copies.

Across those runs, same-boot stock-to-stream comparisons changed 15–43 of
921,600 RGB pixels by up to three channel levels. Same-mode controls changed
14–42 pixels by up to three levels. A separate D3D12 upload-to-readback check
verified all 700,416 bytes written by ordinary and streaming copies in one
submission. Displayed FPS, GPU execution time and video-memory savings have
no verified improvement from this experiment.

The run directories are `20261207-130731-916-gpu-d3d12-rtv-extent`,
`20261207-130923-002-gpu-d3d12-rtv-extent`,
`20261207-131202-696-gpu-d3d12-rtv-extent` and
`20261207-131442-680-gpu-d3d12-rtv-extent`. The remaining cost is dominated by
bytes moving from guest RAM to GPU-local storage.

## Index-bounded residency and frame-end refresh

A held tip-off trace counted 8.84 million requested page occurrences over
1,800 D3D12 frames before residency and overlap checks. The draw registers
alone narrowed zero of them. For 16-bit guest index buffers backed by CPU
data, decoding indices reduced the estimated span from 8.32 million page
occurrences to 1.78 million. That estimate counted overlapping requests
and treated all vertex registers as though the draw index selected them.

The live prototype narrowed five reviewed vertex shaders only. It derived
the bounds from the exact index bytes staged for D3D12, handled the
16-bit triangle-strip restart index and fell back on any unverified
configuration. The frame-end page experiment independently alternated the
existing refresh with carrying residency forward. Both comparisons used
the held North Carolina at Duke tip-off.

| Same-boot mode | Vertex MB per D3D12 frame | Vertex copy commands per frame | Median phase guest p99 |
| --- | ---: | ---: | ---: |
| Full ranges | 15.598 | 155.4 | 27.43 ms |
| Index-bounded ranges | 15.599 | 301.2 | 25.76 ms |
| Frame-end refresh | 15.587 | 155.4 | 27.25 ms |
| Carry pages forward | 7.272 | 98.5 | 26.74 ms |
| Frame-end refresh, repeat | 15.598 | 155.4 | 27.05 ms |
| Carry pages forward, repeat | 7.279 | 98.5 | 28.66 ms |

Narrowing 190 requests per frame deferred pages until later draws. Actual
bytes were unchanged and copy commands rose by 94%. The prototype was
removed from the SDK preparation path.

Carrying residency forward reduced vertex upload bytes by 53% and all
shared-buffer upload bytes by 54%. The latter fell from 16.97 to 7.78 MB
per frame. Cross-mode screenshots differed in 25–41 RGB pixels per
comparison out of 921,600. The largest channel difference was five levels,
compared with three in the same-mode controls. The default frame-end
refresh remains in use. Guest p99 moved in both directions. PresentMon
could not start its trace under the current account, so displayed FPS
and GPU execution time remain unverified.

The byte audit mirrored the exact contents staged for the GPU. When a
request reused a CPU page from an earlier frame, the audit compared it
with current guest RAM and would upload any missing or changed page.
It checked 6.84 million page occurrences in the held-tipoff run and
8.21 million in an unmodified attract-mode run that reached on-court presentation.
Neither run found stale data or a missing snapshot. The audit covers
the tested stock game paths and the pages requested by the compatibility
layer during those windows.

Use `-SharedPageRefresh refresh` or `-SharedPageRefresh retain` on
`tools/benchmark_gpu_path.ps1` to select the existing D3D12 policy for
a separate fixed-tipoff run. The selector records the policy in
`run.json`. The same-boot A/B and byte-audit builds are diagnostics.

Runs were `20261207-131923-430-gpu-d3d12-rtv-extent` for the demand
trace, `20261207-133006-719-gpu-d3d12-rtv-extent` for the bounded
prototype, `20261207-133148-697-gpu-d3d12-rtv-extent` for frame-end
refresh. The repeat was `20261207-133745-183-gpu-d3d12-rtv-extent`.
The byte audits were `20261207-133443-465-gpu-d3d12-rtv-extent` for
held tip-off and `20261207-133607-706-gpu-d3d12-rtv-extent` for
the stock attract mode.

## Moving gameplay validation

`-StockDemo -SharedPageRefresh compare` keeps the stock attract sequence,
game logic, camera, and AI. It alternates the D3D12 page policy every 180
frames in one process, skips the first 60 frames of each phase, and
records graphics-thread CPU time and actual upload traffic for the
remaining 120. The stock run leaves the scene unverified in its metadata.
Use the native readbacks to select an on-court window with
`summarize_gpu_run.py --start ... --end ...`. The default benchmark
continues to use the fixed matchup and held tip-off.

A 225-second audited stock session reached Oral Roberts vs. Davidson and
showed the first-period game clock advancing from 4:50 to 3:29, with
scoring, possession changes and camera changes. The audit found zero
stale pages or missing snapshots in 18,504,771 checks overall. About
12.1 million checks accumulated after the first readback showing live
play. These checks cover CPU-originated pages the renderer reused after
a frame boundary. They compare the exact staged bytes with guest RAM
and would reupload on a mismatch. The run was
`20261207-175552-281-gpu-d3d12-rtv-extent`.

The separate timing run reached Morgan State at San Diego State with
normal AI and an advancing first-period clock. The native readbacks
confirmed on-court action before and through the measured window of
seconds 128–210. The result includes 13 complete phases, or 1,560 D3D12
frames, per policy. The run was
`20261207-175938-984-gpu-d3d12-rtv-extent`.

| Stock gameplay metric | Refresh | Retain |
| --- | ---: | ---: |
| Graphics-thread CPU ms/frame | 5.70 | 5.18 |
| Shared-buffer upload MB/frame | 15.06 | 7.32 |
| Vertex upload MB/frame | 13.84 | 6.73 |
| Shared-buffer copy commands/frame | 299.1 | 149.7 |
| Median phase guest p99 submission interval | 19.25 ms | 19.26 ms |

Retention removed 0.52 ms of graphics-thread CPU time per frame and
51% of shared-buffer upload traffic in the measured gameplay window.
Guest p99 was flat. The gameplay runs did not establish displayed FPS
or parity for manual pause and replay flows. Launcher defaults remain
unchanged.

The DXGI samples can be assigned to the measured A/B phases using their
timestamps. In stock gameplay, peak local usage was 1,075,929,088 bytes
in both groups. The refresh and retention medians were 1,070,948,352 and
1,075,929,088 bytes, respectively. Nonlocal usage stayed at 202,526,720
bytes in both groups. The held-tipoff comparison also showed identical
local and nonlocal medians. Page retention reduces transfer traffic
while leaving the observed D3D12 memory footprint essentially unchanged.

The held-tipoff RenderDoc captures were replayed three times apiece after
discarding the cold replay. The refresh capture had 5,138 timed D3D12
buffer copies totaling 2.679 ms, and the retention capture had 3,327
totaling 1.757 ms. The captures contain 51,732 and 68,976 indexed draws,
respectively. Normalized to 1,000 indexed draws, the buffer-copy action
time fell from 51.8 to 25.5 microseconds. These captures came from
separate launches and contain different numbers of draws. The replay
figure describes the buffer-copy category and cannot establish live
frame GPU time or displayed FPS.

## Writes through the physical RAM mapping

The physical RAM mapping bypasses the guest virtual-page protections.
File reads into physical RAM already trigger exact invalidation callbacks.
D3D12 memexport and resolve readbacks follow the GPU ownership path.
The additional diagnostic recorded page addresses for seven direct
command-processor write sites and XMA output rings. It compared those
addresses with every CPU page staged into the D3D12 shared buffer.

In a 185-second stock attract-mode run that reached live play, shader
event writes, register writeback, and ring read-pointer writeback
touched two physical pages between them. The XMA output rings covered
80 other pages. None overlapped any of the 45,833 staged graphics pages
in the same run. The accompanying exact-byte audit recorded
10,182,746 checks with zero stale pages or missing snapshots. The run was
`20261207-180521-935-gpu-d3d12-rtv-extent`. This is observed coverage of
the instrumented stock workload. Manual pause, replay, and external
writers remain outside that coverage.

## Smaller tiled shared-memory mappings

The CH2K8 D3D12 native launcher now requests 1 MiB mapping units for
the tiled shared buffer. The allocator continues pooling the smaller
units in 4 MiB physical heaps. Mapping units cover less unused guest
address space while preserving the GPU addresses, upload contents and
command ordering. Accurate D3D12 retains the 4 MiB SDK default. Devices
without tiled-buffer support use the existing committed-buffer fallback.

Four fixed-tipoff runs in 4–1–1–4 order used the same Release build,
1280×720 RTV path and refresh policy. The memory figures below are from
the game's DXGI process samples. Heap bytes are the sum of sparse
backing allocations recorded since launch.

| Mapping unit | Heaps | Backing MiB | Local median MiB | Local peak MiB | Guest p99 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 4 MiB A | 71 | 296 | 1000.5 | 1204.5 | 26.59 ms |
| 1 MiB A | 61 | 245 | 949.7 | 1154.4 | 27.10 ms |
| 1 MiB B | 61 | 245 | 949.7 | 1152.9 | 25.81 ms |
| 4 MiB B | 70 | 292 | 995.8 | 1202.8 | 27.32 ms |

Local median usage fell by 46–51 MiB. Guest p99 and process CPU use
had overlapping ranges across policies. A native D3D12 readback ran
the same allocator with 1 and 4 MiB mapping units and verified every
byte across six disjoint 1 MiB regions, including pooled mappings with
nonzero heap offsets. All four game launches produced two nonblack
held-tipoff readbacks. Poses and overlays can vary across those
launches, so the hardware byte check supplies the exact comparison.

Use `-SparseAllocationMiB 1` or `-SparseAllocationMiB 4` with
`tools/benchmark_gpu_path.ps1`. The selector enables allocation counters
and records the mapping size. The runs were
`20261207-180921-746-gpu-d3d12-rtv-extent`,
`20261207-181016-817-gpu-d3d12-rtv-extent`,
`20261207-181112-324-gpu-d3d12-rtv-extent`, and
`20261207-181207-426-gpu-d3d12-rtv-extent`.

A 150-second stock attract-mode smoke test with 1 MiB mappings reached
live play and produced ten nonblack readbacks. The run was
`20261207-181302-871-gpu-d3d12-rtv-extent`.

## Vertex-only reuse

The D3D12 draw path checks the three vertex-fetch masks before calling
the range builder. A draw with all its fetches marked resident avoids
the range scratch arrays and fetch decoding.

With vertex-only reuse enabled, the shared buffer tracks the pages most
recently staged by a vertex upload. Vertex requests can use these pages
after the regular frame refresh while other requests use the original
validity rules. CPU invalidation clears the same bits under the same
lock, and GPU writes and subsequent uploads by other consumers remove
the vertex provenance. Full invalidation, cache clear and mapping shutdown
discard the saved bits. The opt-in path requires the existing physical
memory invalidation callback and still checks sparse allocation.
A single vertex range inside one validity word returns immediately when
all its bits are resident.

Use `-VertexResidency compare` for a same-boot A/B with the regular
frame refresh running in both phases. The report records the selected
policy. The `reference` and `optimized` modes select it for a complete
run. The draw-side fetch mask shortcut applies in both modes.

The Release same-boot comparison used 840 held-tipoff frames per mode
in seconds 32–77 of `20261208-140815-107-gpu-d3d12-rtv-extent`.

| Metric | Reference | Vertex reuse |
| --- | ---: | ---: |
| Graphics-thread CPU ms/frame | 6.55 | 5.64 |
| Vertex uploads MB/frame | 15.59 | 7.35 |
| All shared-buffer uploads MB/frame | 16.97 | 8.84 |
| Vertex copy commands/frame | 155.5 | 116.5 |
| Median phase guest p99 interval | 21.31 ms | 21.79 ms |

Median local VRAM usage was identical at 949 MiB. All 16 readbacks
contained rendered output. Compared across modes, sampled readbacks
differed by 18–36 of 921,600 RGB pixels, with a maximum channel delta
of 3. Same-mode pairs varied by 24–42 pixels and up to 4 channel levels.
The comparison did not establish byte-identical output or displayed
FPS. The fetch-mask shortcut is in the standard path. Cross-frame
reuse retains the reference launcher default pending graphical parity.

## Moving geometry and speculative invalidation

In moving Butler at Western Carolina gameplay, 22,171 of 31,776
recurring sampled reference uploads (69.8%) had unchanged page contents.
The other 9,605 changed. The existing policy evicted 2.29 million
watched vertex pages outside actual write ranges versus 91,777 within
those ranges. The page digests were diagnostic only.

An experiment kept stable neighboring pages watched. It reduced vertex
uploads from 6.87 to 6.64 MB/frame but increased fault callbacks by 3.6%,
vertex copy commands from 118.7 to 121.7/frame, and graphics-thread time
from 5.60 to 5.70 ms/frame. It was removed. The results use seconds
125–200 of `20261208-145012-717-gpu-d3d12-rtv-extent`.

The narrower batch keeps the original invalidation rules. It lets
guest index fetches reuse previously watched vertex pages in the
existing D3D12 shared buffer. Ordinary vertex fetch writes invalidate
residency on a type, address, or size change. The shader still receives
the full fetch state, including endian and padding changes. Use
`-StockDemo -VertexResidency compare` to compare the batch with the
original frame-refresh policy during moving play.

The Release comparison used 840 moving gameplay frames per policy in
seconds 125–185 of `20261208-145504-574-gpu-d3d12-rtv-extent`, with
UT Arlington at Duquesne and the stock camera and AI active.

| Metric | Frame refresh | Geometry retention |
| --- | ---: | ---: |
| Vertex uploads MB/frame | 12.64 | 6.48 |
| Shared-buffer uploads MB/frame | 13.72 | 7.54 |
| Vertex copy commands/frame | 150.3 | 84.9 |
| Graphics-thread CPU ms/frame | 5.82 | 4.71 |
| Median phase guest p99 interval | 30.67 ms | 19.85 ms |

All 14 native readbacks rendered. The comparison measures the batch
against frame refresh, including the previously implemented vertex
retention. It does not isolate the two new changes or establish
displayed FPS, frame-exact parity, or live mod behavior. Launcher
defaults remain on the existing policy.
