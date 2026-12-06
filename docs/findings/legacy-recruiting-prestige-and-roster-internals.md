# Legacy internals: prestige, recruiting, CPU targeting and the roster format

## Question and method

This extends [Legacy mode internals](2026-11-10-legacy-mode-internals.md) with what has since been traced in the
generated code and the retail image, and checked against a running Legacy and its save files: how prestige moves
through a season, how interest is added and by whom, how the CPU ranks recruits, how recruit points are funded, which shot-clock reset
applies when the offense keeps the ball, and how the roster block is laid out on Xbox 360 next to the PS3 format. Evidence is a
function, an address and an observation. Claims are marked [CONFIRMED] (code read and runtime-observed, or read in
two independent ways), [LIKELY] (one line of evidence) or [GUESS].

## Prestige

- [CONFIRMED] The program prestige score `sub_84D09CF0` is a decaying four-part window over the team record:
  `score = 0.50 x part0 + 0.30 x part1 + 0.15 x part2 + 0.05 x part3`, with `part0` = `+0x2B0` bits 3-11 (this
  season) and `part1..3` = `+0x2B4` bits 23-31 / 14-22 / 5-13 (the three seasons before).
- [CONFIRMED] `part0` reads 0 for every team until late in the regular season (between early January and early
  February in the observed season), then is computed for all teams at once.
- [CONFIRMED] At the season start the window shifts exactly: the old `part0..2` become `part1..3` for all 345 teams,
  and the new `part0` restarts at 0. Observed by reading every team's record at seven dates across one season and
  the following season start.
- [CONFIRMED] 21 functions read the score, among them the coach carousel (`sub_84BCA800`) and an achievement check
  (`sub_84BD78E0`).

## Interest: who adds it, and how

- [CONFIRMED] Every interest add goes through `sub_84BF0B50(r3 recruit, r4 team, r5 coach, r6 task, r7 flag)`.
  It computes the points and calls `sub_84BF0580(r3 recruit, r4 team index, r5 points)`, which inserts or adds to
  the team's node in the recruit's list, clamps at `0x7FFF` and keeps the list sorted.
  - **Correction** to the existing note: the recruit is the first argument and the team the second, for both
    functions. A runtime hook that calls `sub_84BF0580` this way and re-reads the node afterwards saw it grow by
    exactly the points added, every time, over several thousand calls.
- [CONFIRMED] Base points by task (`0x8212EA64`): Email 1, Phone 5, Game Tape 5, Home Visit 30, Scout 15, Campus
  Visit 40, Offer 40, Rescind -60. Types 0/1/3 are scaled by a coach factor of 1.00-1.50 (`0x8212EA84`), type 5 by
  the staff sum; the result is rounded half up.
- [CONFIRMED] Callers of `sub_84BF0B50`, all of them:
  - the CPU planner `sub_84BF5508`, from `sub_84BF5FA0`, which skips user teams;
  - the user's task path `sub_84BF4EA0`, from `sub_84C3E678`;
  - the calendar-queue resolver `sub_84BF0EC0` (deferred visits).
  - No indirect pointer to it exists.
  - At runtime: 8,000-12,000 calls a sim week in season, about 99.7% of them CPU.
- [CONFIRMED] `sub_84BF0580`'s only other caller is the yearly class build `sub_84BF6260`, which seeds +1 for each
  team's top-15 recruits.
- [CONFIRMED] Loading a save does not add interest: the loader `sub_84BF2AF0` and the saver `sub_84BF28B8` copy the
  pools and the calendar queue as memory blocks and rebase pointers; `sub_84BF0648` only resets.
- **Correction** to the existing GUESS that recruit flag bit 2 means committed: [CONFIRMED] in season that bit is set
  on 1,990 of 2,000 recruits, so it isn't a commitment flag. No in-season field marks a signing (below).

## The recruit's school score: distance

- [CONFIRMED] One of the five terms of `sub_84CFDF78` is distance: `sub_84D04160(hometown, team +0x15A)`.
  - **Hometown** = the recruit record's `+0x44` word, bits 3-12 (a location id).
  - **Location table:** `[hdr+0x5C]`, count `[hdr+0x58]` (764), 16-byte records. Record `+4` packs latitude (bits
    9-17) and longitude (bits 0-8), each signed 9-bit, in quarter degrees. `hdr` = `[0x84F993FC]`.
  - **`sub_84D04160` returns miles:** 17.275 miles per quarter-degree, longitude scaled by the cosine of the mean
    latitude. An unknown location returns 4000.

## How the CPU ranks recruits

- [CONFIRMED] `sub_84BF5508` (per CPU team) loops over the recruits. For each candidate it builds a 16-byte record
  and keeps a top-15 list, insertion-sorted on a ranking value. The record also stores the distance; the sort uses
  only the ranking value.
- [CONFIRMED] The planner's team type is `t = sub_84D06108(team) = [[team+24]+10]`, the team's **conference type**:
  0 = low-major conferences, 1 = mid-major, 2 = upper mid-major (Atlantic Ten, Conference USA, Mountain West),
  3 = the six power conferences, 4 = non-recruiting pseudo-conferences (Classic Teams, Created Teams, the amateur
  league, the NCAA and Top 25 lists).
- [CONFIRMED] The ranking value `sub_84BF51F8` is
  `f10[t] x likelihood + f11[t] x max(4000 - miles, 5) x 0.25 + f12[t] x (f1 x 0.5 + 1) x f3`, then two fixed
  recruit-flag bonuses (+50, +25) and a position factor (1.0 / 0.98 / 0.95). Here likelihood is the recruit's own
  school score for that team, scaled.
  - Weight tables, by `t`:
    - `f12` @ `0x8212ECD0` = 0.45 / 0.49 / 0.52 / 0.55 / 0 / 0.25;
    - `f10` @ `0x8212ECE4` = 0.25 / 0.25 / 0.25 / 0.25 / 0 / 0.3;
    - `f11` (distance) @ `0x8212ECF8` = **0.30 / 0.26 / 0.23 / 0.20 / 0 / 0**.
  - Distance weighs most for low-majors and least for power programs.
- [CONFIRMED] Measured at runtime over two sim weeks (about one million evaluations): the distance term is 17-25% of
  the mean ranking value and 23-39% of its spread, falling from low-major to power. Candidates average about 1,400
  miles away.
- [CONFIRMED] Even so, CPU signings are geographically random. Over one class rollover (1,164 signings, 337 teams),
  the share signed from a team's own region (8 equal-recruit regions) was 0.126, against 0.122 by chance, with every
  conference type near chance.
- [LIKELY] The recruit's own choice decides it: distance is one of five preferences in `sub_84CFDF78`.

## Recruit points: the pool

- [CONFIRMED] Each team's recruit-point pool is the u16 at team `+604`. Its only writers besides the spender
  `sub_84BF3238` are the season-start reset `sub_84BD7A80` and the pool event `sub_84BE3F08`.
- [CONFIRMED] `sub_84BD7A80` sets every team's pool to its conference tier's amount (`sub_84CEC1A8`) at each season
  start and at a new Legacy.
  - [CONFIRMED] The lowest tier gets 3,000.
  - [LIKELY] The others get about 4,500 / 5,000 / 6,000 (from week-one pools plus week-one budgets).
- [CONFIRMED] `sub_84BE3F08` is task 11 of the calendar task table at `0x82005594` (19 handlers, among them the CPU
  planner `sub_84BF5FA0` and the weekly budget `sub_84BD8C70`). It adds 500 / 900 / 1,200 / 1,500 by tier, and it
  fires in the offseason too (+500 observed right after offseason recruiting starts).
- [LIKELY] The weekly budget is the pool divided by the weeks left.

## Job security

- [CONFIRMED] The three job-security fields documented in the existing note (`+596`, `+600`, `+602`) are stored in
  the save's team record. They read back identically from memory and from the save (below).

## Shot clock: the reset when the offense keeps the ball

- [CONFIRMED] After a possession ends, `sub_84A07660` resets the shot clock fully only when possession changed. Otherwise it calls `sub_84A06790`, which sets the live clock to max(clock, the threshold at `0x859FD9E4`).
- So `0x859FD9E4` is the reset applied when the offense keeps the ball: the slot a 20-second offensive-rebound rule occupies.

## Roster block: Xbox 360 vs PS3

- [CONFIRMED] Both platforms store a 4-byte big-endian length followed by the ROST block.
  - The header is (count, delta) pairs from `+8`; a table's target = field + 4 + delta.
  - The 360 and PS3 rosters have the same 21 tables with the same counts.
- [CONFIRMED] Player rows are **316 bytes on 360 and 308 on PS3** (also the 10-row table at header `+0x10`). Every
  other table has the same stride.
  - The interest pool (16,000 x 24), the recruit table (2,000 x 216) and the location table (764 x 16), among
    others, are byte-identical between a stock 360 roster and a PS3 roster.
- [CONFIRMED] Same offsets and encodings on both, checked by value shape over all 5,685 rows: names (relative
  pointers at `+0x10` / `+0x14`), jersey `+0x1B`, height `+0x3A`, position `+0x3B`, 30 ratings (u16 x 100 from
  `+0x3C`), potential `+0x7F`, confidence `+0x80`.
- [CONFIRMED] **The word at row `+156` holds weight on both, in different bits: bits 5-13 on 360, 11-19 on PS3.**
  - `sub_848384B8` extracts bits 5-13 of player `+140` (row `+156`) for a number formatter (`0x84846B60`).
  - On the 360 file those bits are 133-360 for every player, mostly multiples of 5.
  - Bits 0-4 are zero; bits 14-31 hold a value that isn't identified.
- [LIKELY] Class, redshirt, hand and scholarship are packed differently on 360: the PS3 bit positions give
  implausible values on a 360 file.
- [CONFIRMED] Team roster: count = u16 at team row `+0x188`, up to 18 slots of relative pointers at `+0x6C`
  (player bias `0x11`). Slots past the count hold empty pointers. A stock roster has player rows that no team
  points at.
- [CONFIRMED] The stock 360 roster's string pool has a 204,417-byte zero run at payload `0x36D07C`. A PS3 roster
  edited with a community editor has many of its names stored in the same range: it is free string space.

## The Legacy save, and detecting signings

- [CONFIRMED] A Legacy save (`Legacy1.FXG`) contains a full ROST block at file offset `0x438`.
  - The runtime team record (704 bytes) is the ROST team row's target - 1.
  - Its bytes from `+0x19C` on match memory exactly. Prestige read from saves matched memory for all 345 teams at
    seven dates.
- [CONFIRMED] **No in-season field marks a signing.** Signings appear as new players on team rosters right after
  "Advance to next season?" is answered YES, before the season-start reset.
  - Diffing team rosters between two saves across one class rollover:
    - 1,208 players are new on a roster, each with a team;
    - 1,192 match a recruit by full name (16 don't, 0 ambiguous);
    - 44 players changed teams.
  - Against the interest lists just before the rollover: 81% signed with the team leading their list, 89% with a
    team on it.
  - [CONFIRMED] Live, a daily roster diff (team `+0x3C` slots, count `+0x158`; player names at `+0` / `+4`) found the
    same 1,165 matched signings and 44 moves on the day after the rollover.

## Limits

- The ranking value's likelihood and `f12` inputs (the planner's `f1` / `f3`) are named by role, not by field.
- The 18-bit value in the 360 weight word, and the 360 positions of class, redshirt,
  hand and scholarship are unmapped.
- The tier pool sizes above 3,000 are LIKELY, not read from `sub_84CEC1A8`'s table.
