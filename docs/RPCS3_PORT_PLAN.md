# RPCS3 mod port

The Xbox recomp loads one project-maintained CHMOD ABI 2 DLL through its
existing native extension loader. The DLL requires native-code opt-in and
checks the exact runtime executable digest before binding. Distribute
versioned data packs through CHMOD for assets and supported settings. The
runtime executable and vanilla assets stay untouched. See the
[distribution policy](MODDING_POLICY.md) and [DLL workflow](EXTENDING_THE_DLL.md).

Treat the two RPCS3 revisions as duplicate descriptions of behavior. Implement
one Xbox feature per behavior and expose mutually exclusive variants through
one setting. The menu column describes the intended placement. The match-rule
prototype currently reads profile JSON, and the existing scorebug menu selects
artwork styles.

| Behavior | Intended menu or workflow | Xbox status |
| --- | --- | --- |
| 30-second shot clock, modern three-point distance | Game Rules | Exact-build DLL hooks available for gameplay acceptance. Court paint requires a matching overlay. |
| Scorebug team text, rank and record | Presentation, one team-label selector | Shared scorebug provider exists. These text modes and automatic conference/postseason logos need Xbox data bindings. |
| Pregame card rank and Team Select rank | Presentation, independent choices | Trace the two Xbox screen data providers. |
| PS5 and Xbox One glyphs | Presentation, one button-glyph selector | Resolve Xbox glyph assets and package style variants. |
| 60 FPS on all screens | Video | Trace native timing and pacing before changing frame limits. |
| Quick Game team order | Team Select | Trace Xbox list construction and preserve eligibility filters. |
| PF/C dribbling tier | Gameplay | Exact-build DLL hook available for batch gameplay acceptance. The Xbox initializer at `848AAC20` writes tier 2 for the position-only branch and otherwise compares the packed rating at rating record +62 to 80 after division by 100. |
| Taller guards and wings, two center height presets, skilled bigs, two international recruit presets | Legacy Recruiting | Trace the Xbox generation stages. Center height and international tier each use one selector. |
| Occupied player slot protection | Legacy integrity | Verify Xbox player allocation and all membership references before treating this as a retail defect or applying a fix. |
| Transfer frequency, two unhappiness presets, no sit-out | Legacy Recruiting | Trace Xbox filters, state writers and eligibility commit. Frequency uses one selector with Stock, More, Much More, Maximum, Maximum with looser value gate, and Extreme. |
| Big East venue and NCAA venue rotation | Legacy Tournament | Resolve Xbox arena identifiers and schedule writes. |
| 68-team field, First Four progression and display | Legacy Tournament | Use one field-size setting after selection, advancement, views and persistence work together. |
| CPU coach career record, coach carousel service threshold, award weighting, freshman early declarations | Legacy settings | Trace each Xbox data owner and behavior independently. |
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
recruiting. The Xbox Legacy findings identify recruiting pools and tasks but
have yet to establish the transfer queue model or show that a college-player
record can satisfy the stock prospect record contract. PS3 addresses, types,
queue limits and eligibility rules cannot establish those Xbox contracts.

At pool creation, admit each eligible departing player once and record the
source school. During the recruiting window, reserve scholarships using the
same accounting as ordinary recruiting and revalidate before signing. Confirm
the outcome for unsigned players through the Xbox Legacy calendar before
enabling the portal. Use the verified Xbox membership commit for a signed
player, with the same side effects as a stock transfer. Repeating a commit or
reloading at the boundary must leave one roster membership and one scholarship
charge. Keep the current stock transfer path for saves with the portal off.

Verify save and reload before the window opens, while offers are active,
after signing and after rollover. Compare original and destination rosters,
scholarship balances and player stats across each boundary. Include a full
roster, simultaneous offers, an unsigned player, a redshirt and profiles
with and without immediate eligibility. Enable or disable the portal at a
verified offseason boundary once persistence and recovery are established.
