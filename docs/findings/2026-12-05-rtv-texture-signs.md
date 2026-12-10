# Fixed texture signs in the D3D12 RTV pixel shader

The prior North Carolina–Duke capture recorded guest pixel shader
`034B7FAD4F7D94A6` with native DXBC hash `94e5f2cb`. Its repeated 663-index
draws occupied the highest-duration entries in the GPU replay. The shader
extracts texture signs from the system constant buffer ten times for Xenos
fetch slots 0–2. The selected draw uses gamma RGB and unsigned alpha in slot
0 and unsigned channels in slots 1–2.

The D3D12 pipeline selects one additional translation for that guest shader
when the active RTV path and the exact swizzled signs match. The check also
requires valid texture fetch types and data addresses. Other draws retain the
normal translation. The specialization supplies the exact sign word to the
existing DXBC instructions. It leaves all texture resources, samplers and
descriptors in the existing cache and binding path.

## Same-capture GPU comparison

An offline candidate replaced the ten dynamic reads with the captured sign
word. A subsequent live D3D12 run selected the guarded variant and dumped the
runtime-generated DXBC. The RTV replay comparator matched 31,457,280 bytes of
color and depth/stencil attachments at each of events 8494, 65523 and 129412
for both candidates.

| AMD GPUTime | Original | Candidate |
| --- | ---: | ---: |
| Prototype target draw, median of three warmed pairs | 0.16952 ms | 0.15280 ms |
| Runtime variant target draw, median of four pairs | 0.17172 ms | 0.15366 ms |
| Runtime variant target draw, range | 0.17064–0.17452 ms | 0.15252–0.15420 ms |

The runtime variant reduced the median GPU time of that draw by 10.5%.
Whole-capture timings moved in both directions across the pairs. The shader
switch stayed experimental while live frame timing and broader visual
coverage were measured.

The runtime variant was also tested on a held-tipoff recording made with
the capture worker synchronized to the benchmark hold. Color and
depth/stencil matched byte for byte at events 1501, 25222 and 49007,
covering 31,457,280 attachment bytes at each checkpoint. Across four
pairs, median GPUTime for the targeted draw fell from 0.08342 to
0.07518 ms, a 9.9% reduction. Whole-recording totals moved in both
directions. The capture is `20261205-161208-298-capture-baseline`.

The later checksummed recording `20261205-202200-401-capture-baseline`
uses the fixed simulation step and per-tick random stream. Five warmed
replays returned all 65,567 timed events in every trial. `ch2k8_replay
CAPTURE PREFIX --trials 5` ranks each event by its median and records the
minimum and maximum separately. The 59.158 ms sum of per-event medians
included 35.393 ms of indexed draws, 10.127 ms of other draws, 7.471 ms of
compute dispatches, 3.958 ms of buffer copies, and 1.957 ms of texture copies.
These totals describe the recorded command stream across multiple frames.

The largest individual copy moved a 1280×720 texture into a 3,686,400-byte
readback buffer while the benchmark screenshot was running. The capture
worker now completes before that screenshot readback starts. The leading
recurring draw used the same guest shader as the earlier measurements.
Four paired trials reduced its median from 0.08576 to 0.07560 ms, an 11.8%
gain. Color and depth/stencil were byte-identical at events 25645, 73676
and 193456. Whole-recording performance still varied between pairs.

In the clean capture `20261205-202757-724-capture-baseline`, the screenshot
occurred five seconds after RenderDoc logged completion. The readback no
longer appeared among the leading actions. Indexed and non-indexed draws
accounted for 47.705 ms of 61.520 ms summed action medians across 68,753
events. All 15 leading events used the same guest pixel shader. These
measurements prioritize recurring shader work over the diagnostic copy.
In four paired trials on that clean capture, the targeted draw went from
0.08620 to 0.07690 ms median GPUTime, a 10.8% reduction. Color and
depth/stencil matched byte for byte at events 49671, 193263 and 229188.
Whole-recording medians were 62.14 and 62.24 ms. This test found a
draw-level gain with whole-recording times within the trial spread.

## Fixed texture dimensions and biases

The shader reads sizes 640×360, 512×512 and 640×360 from the three texture
fetch constants. All three have zero LOD bias and zero result exponent
adjustment. A separate opt-in variant folds the exact dimension field and
the two zero biases while retaining the existing sampling and descriptor
paths. It requires three valid unstacked 2D fetches with the audited signs,
dimensions and bias values. A mismatch in the additional fields retains
the signs-only path if its own checks pass.

Use `-RtvTextureSigns optimized` for the signs-only control and
`-RtvTextureSigns static-fetch` for the new variant. The benchmark summary
reports their translations separately. Both paths were experimental during
these tests.

The prototype replaced ten size reads and twenty bias reads in the DXBC.
The Release runtime selected and dumped the guarded variant during a live
tipoff. Its output matched the signs-only control byte for byte over
31,457,280 attachment bytes at each of the three replay checkpoints in
`20261205-202757-724-capture-baseline`. In four warmed pairs, median GPUTime
for the targeted draw fell from 0.07064 to 0.06484 ms, an additional 8.2%
reduction. Whole-recording medians were 56.75 and 56.68 ms across 68,753
timed events. The whole-recording change is small relative to trial spread.

Both live test runs produced the expected shader translation and reached the
held tipoff. Guest submission p50 was 16.72 ms with signs only and 16.70 ms
with static fetch. Guest p99 was 25.20 and 27.18 ms respectively. Mean process
CPU use was 1.268 and 1.274 cores. Peak local DXGI usage was the same in both
runs. Their first readbacks differed in 3,562 of 921,600 RGB pixels, so these
independent launches provide a smoke test and a frame-pacing observation.
The same-capture replay remains the controlled fidelity comparison.

```powershell
./tools/benchmark_gpu_path.ps1 -Profile d3d12-rtv-extent -Executable $game `
    -GameData $assets -GpuStats -RtvTextureSigns baseline
./tools/benchmark_gpu_path.ps1 -Profile d3d12-rtv-extent -Executable $game `
    -GameData $assets -GpuStats -RtvTextureSigns optimized
```

The benchmark also records DXGI local and nonlocal memory usage and budget at
one-second intervals. The report includes the sampled run peak and the
median and peak for the verified gameplay window. These describe the game's
DXGI usage on its active D3D12 adapter. Shared upload bytes measure traffic
through staging resources and are reported separately.

## Live measurements

Three fresh 1280×720 launches on an RX 6650 XT reached the held tipoff.
Each used the same executable, synchronous shader compilation and the RTV
empty-transfer shortcut. Each reported approximately 60 guest submissions per
second in its 20-second measurement window. Displayed frame timing was not
collected. Local and nonlocal figures below are DXGI usage in decimal MB.

| Run | Guest interval p99 | Mean process CPU cores | Peak local | Window median local | Window median nonlocal |
| --- | ---: | ---: | ---: | ---: | ---: |
| Reference | 23.15 ms | 1.39 | 1,264 MB | 1,208 MB | 168 MB |
| Texture signs | 18.88 ms | 1.32 | 1,264 MB | 1,261 MB | 122 MB |
| Upload staging trim | 20.87 ms | 1.39 | 1,277 MB | 1,273 MB | 117 MB |

The captures showed different poses and pregame overlays. Use the table to
describe the observed load on this machine. Timing and memory differences
between these launches cannot isolate either switch. The trim reported 187 MB
of cumulative staging releases over its full run and showed no reduction in
sampled peak local memory. It remains an independent benchmark switch.

A separate local build let the stock tipoff advance for four seconds before
holding the tick. Both launches displayed the scoreboard, but the player
poses and the Demo Mode label still varied. Of 921,600 RGB pixels, 513,079
differed between the two first readbacks. The benchmark keeps its earlier
hold point. A later timer threshold alone cannot make independent live
launches suitable for frame-by-frame parity or end-to-end timing claims.

The held tipoff still generates roughly 1 GB of shared staging uploads per
second. Earlier draw profiling identified vertex residency as the largest
sampled CPU-side compatibility stage. The follow-up experiment measures
uploads by consumer and tests how many byte-identical pages can stay in place.

## Direct comparison with the original shader

The later held-tipoff capture `20261207-134057-725-capture-baseline`
again ranked the same shader pair highest. The 15 leading timed draws
used the same pair at approximately 0.082 ms per action. The runtime
static-fetch shader was compared directly with the original in three
paired measurement trials after warming both variants.

| AMD GPUTime metric | Original | Static fetch |
| --- | ---: | ---: |
| Target draw median | 0.08136 ms | 0.06592 ms |
| Sum of action counters per replay, median | 55.12 ms | 54.40 ms |

The draw took 19% less GPU time. The summed action times dropped 1.3%
across the capture. Those sums include multiple guest frames.
Displayed FPS remains unmeasured. Color and depth/stencil matched byte for
byte across 31,457,280 attachment bytes at each of events 13157, 129268
and 268812. The shader still uses the existing textures, samplers and
descriptor bindings.

An offline prototype removed the outer dispatch loop and switch from
the same straight-line shader. It produced identical attachment bytes
and effectively flat draw time. Baking the full sampled pixel constant
block changed color bytes and was rejected. Trials folding only one
constant vector matched attachments but did not produce a consistent
whole-replay improvement.

Automatic and Native D3D12 now enable the existing texture-sign and
static-fetch paths. Pipeline selection still checks the exact guest
shader, valid texture sources and signs. Folding the dimensions and
biases also requires the audited fetch layout. A layout mismatch uses
the signs-only variant where applicable, and other shaders keep the
ordinary translation. Accurate D3D12 and Vulkan retain their existing
paths. The benchmark still accepts `-RtvTextureSigns baseline`.

A 155-second stock attract-mode run using the new native settings
translated the audited static-fetch variant, reached live play, and
produced ten nonblack readbacks. The run was
`20261207-182210-838-gpu-d3d12-rtv-extent`.
