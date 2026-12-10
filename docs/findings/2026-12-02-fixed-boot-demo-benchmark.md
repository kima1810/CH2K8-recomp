# Fixed boot demo benchmark

The unattended benchmark uses North Carolina at Duke in the stock
boot-time demo. The game chooses stock team 11 (Duke) for the home slot
and team 16 (North Carolina) for the away slot. The arena is Cameron
Indoor Stadium.

## Run the benchmark

Use a Release game built with the current codegen and the same game data,
graphics settings and shader-cache settings across the runs being compared.
The launcher creates a fresh user-data directory per run unless `-UserData`
is supplied. Leave the demo unattended after launch.

```powershell
./tools/benchmark_gpu_path.ps1 -Profile d3d12-rtv-extent -Executable $game `
    -GameData $assets -GpuStats -RenderTargetTransfers compare
python ./tools/summarize_gpu_run.py $runDirectory
```

`run.json` records the team indices, the verified held tipoff and the
measurement window. Native image capture waits for the held tipoff.
If the executable lacks the hook or the expected stock teams are unavailable,
the launcher reports a failed benchmark after preserving the captures.
Check both native readbacks for arena gameplay. Frame captures, the process
CSV and the ReXGlue log accompany the report. PresentMon can supply GPU busy
time and displayed frame metrics on a session that can capture ETW events.

For an unattended RenderDoc capture of the same matchup, use the capture
launcher with `-FixedBootDemo` and the desired render-target path.

```powershell
./tools/capture_gpu_workload.ps1 -FixedBootDemo -RenderTargetPath rtv-extent `
    -Executable $game -GameData $assets -RenderDoc $renderdocCommand
```

In fixed-demo mode, the RenderDoc capture delay begins when the gameplay
tick is held. The default is four seconds after the hold. Reuse one resulting
`.rdc` for shader and other RenderDoc replay comparisons to keep the player
poses, geometry and texture inputs identical. This measures the captured
native workload. Separate live runs are needed for guest command processing
and other CPU work that replay has already recorded.

The benchmark skips the splash and pregame waits, fixes the stock tipoff
camera and holds the game update at the opening tip. The renderer continues
submitting frames. To check two live launches, pass the baseline run directory
to the summary tool.

```powershell
python ./tools/summarize_gpu_run.py $candidateRun --reference-run $baselineRun
```

The tool requires verified teams and a held tipoff in both runs. It compares
every RGB readback in both runs against the first baseline readback. It
reports the number of changed pixels per frame. Current builds also record
the exact XYZ words of each of the ten on-court player positions at the
hold, keyed by roster side and role. The comparison exits with status 1
when any pixels differ or when recorded player positions disagree. This
also catches changes that occur after the hold in the baseline itself.
For checks that require exact GPU inputs, replay one capture.

## Player poses across launches

Three local builds tested whether independent boots could reproduce the same
player poses. Each was run twice at 1280×720 with the fixed camera and
matchup. All builds produced arena readbacks.

| Hold experiment | Elapsed game time at hold | Changed RGB pixels in first readback |
| --- | ---: | ---: |
| First tick with the fixed camera in the stock tipoff phase | 0 seconds in both runs | 523,014 of 921,600 |
| Two seeded guest random streams and a fixed 1/60-second tick at the existing hold point | 2.0166655 seconds in both runs | 507,544 of 921,600 |
| Same experiment with the shared game random stream reseeded at the first simulation update | 2.0166655 seconds in both runs | 513,783 of 921,600 |

The readbacks show players in different positions and stances before any
of the original tipoff time elapses. A matched tipoff clock and the two
seeded streams therefore leave other sources of animation state variation.
The builds were isolated experiments. The default benchmark keeps the
existing hold point. Independent boots remain unsuitable for exact pose
comparisons. The within-launch index comparison and replay of one captured
frame provide stronger controls for renderer measurements while the player
animation initialization is investigated.

The guest traces found the same 123 updates before the transition from
phase 3 to phase 2, 241 before the transition from phase 2 to phase 6, and
122 before the hold marker. Reseeding at the first simulation update made
both random stream checksums agree through entry to phase 3. At the end of
phase 3 only the shared game stream at `0x8576DFA8` had diverged. The other
stream still matched at the hold. This identifies a specific interval and
stream to investigate even with a fixed number of simulation updates.

A per-call trace found different call counts at five shared-stream return
sites during phase 3, including `0x84941198`, `0x849411E8` and `0x84B97210`.
The selector's seed alone cannot control how many values these callers
consume. The benchmark now gives each simulation tick a private seeded
instance of the game's additive generator, uses a fixed 1/60-second update
step, and limits the private stream to calls made by that update thread.
The normal game and other threads keep their stock update and random paths.

Two fresh launches of the checked-in hook held after 121 fixed step updates,
at guest elapsed time `2.0166655`. In the first readbacks 918,697 of 921,600
RGB pixels agreed. The second readbacks differed in 2,915 pixels. Almost all
differences were concentrated around two players. Several other player
regions were byte-identical or differed in single-digit pixel counts. This
controls much more of the live scene. Exact player joint transforms across
fresh boots are still unverified. Use the same captured workload for
comparisons requiring exact input identity.

The checked-in hook runs were `20261205-201933-351-gpu-d3d12-rtv-extent`
and `20261205-202042-050-gpu-d3d12-rtv-extent`. A separate held-tipoff
recording with the same hook is `20261205-202200-401-capture-baseline`.
Its `run.json` records the capture SHA-256 for reuse in replay comparisons.

Follow-up experiments used one random stream per guest call site and pinned
the three-way selection and timing draw in guest routine `0x84941168`. Across
three launches of the per-site build, first frames differed by 248,646 to
289,889 RGB pixels. The pinned-selection build differed by 323,198 pixels
between its two first frames. Holding on entry to the tipoff phase with the
per-tick generator produced two frames at game time zero that differed by
567,135 pixels. The benchmark retains the two-second hold and per-tick
generator. The earlier pair with those settings differed by 29 pixels
between the first and second readbacks within the reference launch. A fresh
launch of the same executable differed from that reference by 258,349 pixels
on its first readback. Two fresh control launches on December 6 differed by
241,212 pixels on the first readback and held at exactly 121 tipoff updates.
The earlier 99.68% agreement does not establish repeatability.

### Formation and visible animation

Three instrumented launches recorded the same sequence of calls in the
opening formation setup. All ten player positions matched bit for bit
at entry to phases 3 and 2 and through the phase 2 sample at update 218.
On update 219, the fifth on-court role in roster side 1 first differed
from the reference in both additional launches. The other nine positions
still matched at the final hold. The probe reads XYZ from the same player
transform fields used by guest routine `0x849C15F0`. It leaves the guest
positions and animation state intact.

The first frames of those two launches differed from the reference by
278,990 and 313,696 RGB pixels. Inspection shows differences throughout
the crowd sections, even though the sampled player positions are nearly
identical. The exact joint transforms and crowd animation state are outside
the XYZ comparison. The per-update random traces also show different
call counts at `0x84B97210` around the first diverging update. The caller
selects from weighted entries. The trace does not establish which entries
affect the player or the crowd.

The Release build with position logging completed two more holds with all
ten XYZ records equal and 5,694 pixels different in the first readbacks.
Giving the secondary random generator a private stream during game updates
still produced a pair that differed by 321,939 pixels. A follow-up trace
counted 38,691 calls outside the game-update scope in each of two launches.
In both launches the arena setup called the random generator 5,002 times
from `0x84B9BA98` and 5,002 times from `0x84B9CE80`. Both call sites run
under `0x84B9C998`.

A local build gave that routine its own seeded streams for each of the nine
arena sections while retaining the stock selection logic. Logs show the
setup running on a separate guest thread before the held tipoff. Two
subsequent launches differed from the first launch by 236,861 and 2,862
pixels. The benchmark retains the existing arena setup.

A write trace on the fifth player's X coordinate recorded the regular
update in `0x84703C00` on every sampled tick. A second write through
`0x84703BD0` first appeared during update 218, between the last matching
formation sample and the first differing one. Both writes ran on the
gameplay thread. An entry trace identified the second write's caller chain
as `0x8490B558` → `0x8490B470` → `0x84703BD0`. Two fresh launches entered
the adjustment on update 218 with identical X and Z words. One added
approximately 0.291 to X and 1.585 to Z. The other added approximately
0.283 and 1.530. A separate launch recorded the same adjustment chain on
update 221 and traced it back to the second actor in the pair-processing
routine `0x8490C798`. The preceding inputs and the full rendered joint
transforms remain unverified.

A three-launch experiment suppressed the pair-processing routine's
position adjustment for that one roster role during the pre-tipoff phase.
The game reached the hold in all three runs, with 70–71 suppressed calls
per launch. The position of the same player still differed. The two
additional first frames differed from the reference by 301,403 and
321,607 RGB pixels. The benchmark retains the stock adjustment.

## Hook scope

`Demo_Menu` calls the stock team selector at guest `0x8472C674`. The codegen
step scopes the benchmark override to that call and reads the stock team
candidates already enumerated by the selector. Both school names and team
indices must match. The game runs its original random selection and uses its
existing team and arena setters with the fixed pair. The `ch2k8_fixed_boot_demo`
setting is off for ordinary launches and enabled by the benchmark script.

## Results from the earlier moving demo

Two fresh Release launches on the RX 6650 XT both logged Duke 11 and North
Carolina 16 about 44 seconds after boot. The D3D12 ROV and D3D12 RTV readbacks
both showed game action at Duke at the two scheduled capture times. The 120-second
captures showed different possessions and camera angles.

The RTV run interleaved reference and bypass samples on eligible draws with
empty transfer lists. Between wall seconds 120 and 180, the reference step
averaged **57.3 ns** over 90,040 samples and the bypass averaged **21.8 ns** over
90,184 samples. This is a **62% reduction in CPU time for that step**. The pass
had no transfer or clear work in either sample group. The timings start after
the eligibility check. The shortcut retains the draw's normal render-target
binding. The preceding title-specific state reuse remains independently
selectable.

The complete RTV run recorded guest submission intervals of 17.24 ms p50
and 34.34 ms p95 in the same window. These intervals describe the mixed A/B
run. PresentMon produced no data rows, so GPU busy time and displayed FPS are
unavailable. The launcher enables the empty transfer shortcut on D3D12 RTV.
Repeated target-state reuse remains an independent experiment.

## Vertex upload comparison

Two more fresh launches used the same executable, SDK, settings and matchup.
Both produced two nonblack readbacks. The table covers wall seconds 120–180.

| Speculative invalidation window | Median upload MB per bin | Approximate upload MB per guest submission | Median copies per bin | Mean process CPU cores | Guest interval p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 64 host pages | 974.9 | 16.06 | 16,351 | 2.17 | 16.68 / 19.01 ms |
| 16 host pages | 770.6 | 15.07 | 12,957 | 1.86 | 17.19 / 34.31 ms |

The 16-page run copied 20.9% fewer bytes per bin and about 6.2% fewer bytes per
guest submission. It also had longer guest frame intervals. Retain the 64-page
default and profile guest write faults before revisiting it. Both settings use
the same write-watch, validity and GPU ownership rules for the pages actually
written.

## GPU replay baseline

The fixed-demo RTV capture at 125 seconds confirmed the same teams on the
rebuilt executable. RenderDoc returned 40,319 timed actions using the AMD
`GPUTime` counter. Their durations sum to 49.80 ms across the capture. Indexed
draws account for 35.82 ms, other draws for 5.99 ms, dispatches for 4.08 ms and
buffer copies for 3.17 ms. These are summed action timings over the capture.

The 15 highest-duration actions all used the same 663-index draw and native
shader pair at approximately 0.165 ms per action. The capture records that
pixel shader as `94e5f2cb` and the vertex shader as `9431c05b`. Identify the
underlying guest workload and compare its shader and texture state on replay
before specializing it. The draw is a separate GPU investigation from the
CPU-side shared-memory upload costs.
