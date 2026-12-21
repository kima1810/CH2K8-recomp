# Historical RPCS3 comparison and Xbox experiments

Use [modding](MODDING.md) for supported features. Treat portal work below as experimental. Startup evidence does not establish season progression or save compatibility.

The Xbox recomp loads one project-maintained CHMOD ABI 2 DLL through its
existing native extension loader. The DLL requires native-code opt-in and
checks the exact runtime executable digest before binding. Distribute
versioned data packs through CHMOD for assets and supported settings. The
runtime executable and vanilla assets stay untouched. See the
[distribution policy](MODDING_POLICY.md) and [DLL workflow](EXTENDING_THE_DLL.md).
Keep the existing scorebug switcher and its asset overlays available alongside
gameplay and Legacy rules. Preserve the selected extensions in the launch
configuration so already-installed mods remain part of the launch.

Treat the two RPCS3 revisions as duplicate descriptions of behavior. Implement
one Xbox feature per behavior and expose mutually exclusive variants through
one setting. The menu column describes the intended placement. The match-rule
prototype currently reads profile JSON, and the existing scorebug menu selects
artwork styles.

| Behavior | Intended menu or workflow | Xbox status |
| --- | --- | --- |
| 30-second shot clock, modern three-point distance | Game Rules | Exact-build DLL hooks available for gameplay acceptance. Court paint requires a matching overlay. |
| Scorebug team text, rank and record | Presentation | Reuse the prior scorebug mod's rank display. Treat any other label variants and automatic conference/postseason logos as separate work only where the existing scorebug lacks them. |
| Pregame card rank and Team Select rank | Presentation, independent choices | Trace the two Xbox screen data providers. |
| PS5 and Xbox One glyphs | Presentation, Button Style | Reuse the existing Xbox/PlayStation menu and conditional DDS package contract. Compare the requested artwork with existing packages before making any additional style variants. |
| 60 FPS on all screens | Video | Trace native timing and pacing before changing frame limits. |
| Quick Game team order | Team Select | Trace Xbox list construction and preserve eligibility filters. |
| PF/C dribbling tier | Gameplay | Exact-build DLL hook available for batch gameplay acceptance. The Xbox initializer at `848AAC20` writes tier 2 for the position-only branch and otherwise compares the packed rating at rating record +62 to 80 after division by 100. |
| Taller guards and wings, two center height presets, skilled bigs, two international recruit presets | Legacy Recruiting | Xbox height, skill and international profile choices are available for batch acceptance. The skilled-big hook scopes the rating remap to the native generator's rating call and preserves its random draw. In-game selectors are pending. |
| Occupied player slot protection | Legacy integrity | The opt-in Xbox allocator guard skips free-pool entries still listed on a school roster. |
| Transfer frequency, two unhappiness presets, no sit-out | Legacy Recruiting | Exact-build DLL hooks and profile choices are available for batch acceptance. The native menu selector is pending. |
| Big East venue and NCAA venue rotation | Legacy Tournament | Resolve Xbox arena identifiers and schedule writes. |
| 68-team field, First Four progression and display | Legacy Tournament | Use one field-size setting after selection, advancement, views and persistence work together. |
| CPU coach career record, coach carousel service threshold, award weighting, freshman early declarations | Legacy settings | The freshman option selects the stock junior cutoffs for freshman draft candidates only. The other Xbox data paths remain open. |
| MyPlayer bench support, stats progression and lineup merit | Player Lock / MyPlayer | Verify Xbox player ownership and live substitution state. Combine overlapping bench behavior where the Xbox implementation permits it. |
| RPCS3 debug variants and probes | Developer diagnostics | Use native diagnostics for corresponding Xbox research. Keep logging controls out of player presets. |

## Recruiting portal

The RPCS3 design is an offseason pool of existing college players integrated
into normal Legacy recruiting. Coaches recruit them through regular contacts,
interest, scholarships and signing. Recruiting labels display their remaining
class and redshirt status, for example `TR SO (RS)`. The existing player
identity must carry through signing so season and career stats, class,
eligibility and redshirt history remain intact.

Use an Xbox recruiting view backed by the original college-player identity.
First trace transfer selection, destination selection, and membership commit
in the supported Xbox build. Trace the calendar transitions, the recruit
serializer, and ordinary signing before allowing that view to participate in
recruiting. Xbox static analysis now identifies the transfer queue, its native
assignment and finalization functions, and the queue serializer. The calendar
callbacks that call assignment and commit still need tracing, along with a
recruiting representation for an existing college player.

At pool creation, admit each eligible departing player once and record the
source school. During the recruiting window, reserve scholarships using the
same accounting as ordinary recruiting and revalidate before signing. Confirm
the outcome for unsigned players through the Xbox Legacy calendar before
enabling the portal. Keep the authoritative player out of any reusable player
pool throughout the signing window. If recruiting requires a temporary prospect
record, preserve its binding to the original player across save and reload and
route signing around freshman/JUCO initialization.

Confirm destination capacity before changing source membership, and verify
the native add succeeds before considering a signing complete. Repeating a
commit or reloading at the boundary must leave one roster membership and one
scholarship charge. Preserve prior school affiliation in past-season records
and awards. Publish the new affiliation at the normal season transition.
Keep the current stock transfer path for saves with the portal off.

Verify save and reload before the window opens, while offers are active,
after signing and after rollover. Compare original and destination rosters,
scholarship balances and player stats across each boundary. Include a full
roster, simultaneous offers, an unsigned player, a redshirt and profiles
with and without immediate eligibility. Enable or disable the portal at a
verified offseason boundary once persistence and recovery are established.

## Xbox transfer pipeline

The generated function bodies for the supported USA Xbox XEX identified in
the [clock research](findings/2026-11-21-match-rule-clock.md) establish the
following native paths.

| Xbox function or data | Role |
| --- | --- |
| `84BE1870` | Resets the queue. Iterates school rosters, reads the packed state at player +140 and applies state, eligibility, random chance and player-value checks before insertion. |
| `84BE7A30`, `85C879A0`, `85C88C6C` | Inserts sorted rows containing player, source and destination pointers. The array has 401 slots of 12 bytes with a maximum active count of 400. |
| `84BE8108` | Iterates the queue and scores candidate schools before choosing destinations. |
| `84BE7C98` | Removes players from their source schools before resolving destination and no-destination paths. The destination path sets scholarship and eligibility fields and calls school insertion. |
| `84BE7F10`, `84BE8048` | Save and load the 4-byte count and 4,812-byte array, translating all three pointer fields against the roster storage. |
| `84BDBA28` | Applies the in-season unhappy-player comparison with class and scholarship factors, then updates the packed state. |

The DLL uses the return address of each relevant call to scope overrides.
The generator still makes its normal RNG draw. The larger frequency presets
alter the caller's chance and player-value thresholds. The in-season override
retains the class and scholarship factors. Immediate eligibility clears the
fresh transfer code in player +132 before destination insertion, preserving
the adjacent class and scholarship fields. The settings leave the native
queue capacity and serializer unchanged.

### Recruiting and signing handoff

Read-only pointer scans in the retail Xbox image locate the stock offseason
callbacks in the table at `8551C0EC`. Use the dispatcher to establish which
entries run on a calendar advance and which gate a screen.

| Table slot | Callback | Portal implication |
| --- | --- | --- |
| `8551C0F8` | `84BE1870`, generate outgoing transfers | Candidate identities become available here. |
| `8551C284` | `84BE8108`, score stock destinations | Portal-controlled rows need to retain their recruiting decisions through this phase. |
| `8551C2AC`, `8551C2D0`, `8551C2F4`, `8551C318` | `84BE1788`, transfer screen condition | Calls `84C5E988`, then checks the native transfer-enable field. These entries alone do not establish a playable recruiting window. |
| `8551C338` | `84BE7BC8`, school counters | The existing queue affects scholarship-related counters before the final membership callbacks. |
| `8551C374` | `84BE1A60`, roster cleanup | Account for player lifetime before calling the native membership finalizer. |
| `8551C380` | `84BE7C98`, transfer finalization | This native step precedes ordinary recruit conversion in the callback table. |
| `8551C38C` | `84BE1C18`, ordinary signing and roster fill | A committed portal prospect must resolve to its original player before this allocates a new player. |

- `84BDB6E8` calls `84D021A0` to prepare the prospect table. The latter
  initializes the recruiting pools at `84BF0648`, walks existing prospect
  records through `84844820`, and generates individual records through
  `84D01B50`. `84BF07C0` recycles interest nodes for an existing record and
  must be accounted for if a slot is reused. This pass retains and advances
  certain existing underclass prospects before generating replacement rows.
  That branch is evidence that an array slot by itself is insufficient for
  identifying a reusable recruit. Prospect table consumers read the header
  count and fixed 216-byte stride.
- The DLL can project an existing Xbox player's name, hometown, position,
  height, and mapped ratings into a prepared prospect record. This uses
  the Xbox prospect-to-player conversion at `84D01130` and rating writes
  at `84D00870` as field evidence. The projection preserves the prepared
  record's recruiting flags and list ownership. A native slot reservation
  and the candidate-to-prospect binding must precede publication.
- `84BF5FA0` calls `84BF5508` to process ordinary recruiting activity for CPU
  and user teams. Keep the portal compatible with its workload and team
  filters so both sides can make offers.
- `84BE1C18` enumerates the native prospect table and checks prospect class,
  flags, and commitment. Its committed path resolves the destination through
  `84BF1E90`, then calls player allocation `84CF6950`, recruit conversion
  `84D01130`, and school insertion `84D0BFD0`. Its later roster-fill path also
  allocates and converts unsigned prospects. A transfer prospect needs an
  explicit route around allocation and conversion on both paths.
- `84BE7C98` calls `84CF6880` for a transfer with no destination. That
  wrapper forwards the player to `84836918` using the pool returned by
  `84843E80`. The pool stores up to 2,500 pointers. The allocator
  `84CF6950` retrieves and removes a pointer from the same pool. Keep pending
  portal players away from the release path until their unsigned outcome is
  resolved.
- `84BCBFF0` writes recruiting state through `84BF28B8` and the transfer
  queue through `84BE7F10` as separate components. The native queue
  serializes player, source, and destination links. A portal prospect link
  requires its own verified persistence and load ordering.
- The outer Xbox load path `84772130` calls `84BCC168` for the matching
  Legacy buffer. Three outer write paths call `84BCBFF0` before advancing
  by the same component-size function, `84BCBF40`. Establish which outer
  path owns durable save completion before attaching the portal write.
- The DLL's portal save codec stores roster identities, prospect bindings,
  and signing state in a versioned payload. In diagnostics mode the adapter
  hashes the Legacy component after serialization and before deserialization
  using its native size. It writes and looks up candidate-only snapshots by
  that hash. Offline tests cover save mismatch, invalid state, truncation,
  and round trips. Completion of the outer native save transaction and
  restoration of playable recruiting state are still open.

The DLL has opt-in queue diagnostics for portal development. Set
`"portal_diagnostics": true` in `chmod-legacy-transfers.json` to count unique
rows after generation and after the Xbox transfer save component is loaded.
The check screens for missing player/source links and duplicate player
pointers. It counts assignments after load and rejects assignments back to
the source school. The log contains counts. Candidate-only snapshots contain
roster-relative player and school identities and live under the profile's
`legacy-portal` directory. The diagnostics leave guest memory and the native
save contents untouched.

The development-only `experimental_portal` toggle exercises a native
publication and transfer-finalization path. It claims only records with
clear listing flags, no commitment and no interest head, then projects the
original player into that prospect. Before `84BE7BC8` updates scholarship
counters, the DLL reads native recruiting commitments, reserves space for
existing stock assignments, and retires the portal prospects. The native
accounting and membership callbacks then consume the same prepared queue.
Unsigned or rejected transfers retain their source membership. Native
recruiting calendar access, the resulting scholarship balances, and save
recovery still require gameplay verification.

Experimental prospects also carry bit 7 of the Xbox prospect flag byte at
`+45`. The relevant Xbox listing and retention accessors test low bits,
and the observed stock writers for those bits preserve the upper bits.
With the experimental DLL enabled, a missing snapshot can be reconstructed
when a marked record uniquely matches a player in the restored transfer
queue by name words, position, height and hometown. A marked record left
unresolved is retired before ordinary signing can allocate a duplicate
player. The marker's persistence across native saves and the results when
the DLL is disabled still need verification.

The experimental entry opens the native `RecruitingMenu` descriptor
(`82155CA0`) once in place of the first incoming-transfer report when the
window has published prospects. The intercepted call is the offseason
script's screen transition at `8478C428`. The remaining offseason script
entries use their stock descriptors. Confirm that the recruiting screen
initializes for the active user team, allows scholarship actions at that
calendar point, and returns to the next offseason step before enabling this
for general play.

For a bound transfer during this window, the scholarship action can pass
the calendar check at `84BF3914`. The stock task checks still apply, and the
source school remains excluded. If the player has no native commitment at
reconciliation, the prototype reads actual scholarship offers from the
prospect's interest list and uses the highest-scoring offer that passes the
roster check. The simultaneous signing pass still applies destination
capacity across the batch.

The experimental CPU can make offers after the stock destination scorer
identifies a fit. The DLL skips user-controlled schools and candidates
without a bound prospect, checks capacity across its offers, and records
the offer in the native recruiting interest list. The CPU entry competes
with user offers during the same reconciliation step. An existing
scholarship offer does not receive a second award of interest points.

The experimental recruiting list and prospect card show the original
college class with a transfer prefix, for example `TR JR` or `TR SO (RS)`.
When the prospect commits, the same views show the regular class label,
such as `JR`. The change is in the two class-text providers. It leaves the
native prospect eligibility class and the original player's class fields
as they were.

The experimental DLL at `1c598ed` initialized successfully on December 1,
2026 with stock Xbox assets and an isolated profile. Startup verifies the
loader accepted the DLL and bound the hooks. Gameplay acceptance still
requires advancing through an offseason, checking that marked prospects
appear in Recruiting, offering a scholarship, and verifying the school
change, player history, class label, and saved state after reload.
