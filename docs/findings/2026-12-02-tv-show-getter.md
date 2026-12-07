# "College Hoops Tonight" getter (Legacy TV-show crash)

## Question and method

In a Legacy season the calendar offers "Watch 2K Sports College Hoops
Tonight?" (NO / YES / SKIP CALENDAR EVENT NOTIFICATIONS / SKIP ALL
NOTIFICATIONS). Answering YES closes the game. What is the unresolved target?
Read the runtime log, then the call site in the generated code, then the
referencing data and the original bodies in the retail XEX. Re-test the same
prompt with the target listed.

## Evidence

- [CONFIRMED, runtime log] Legacy season, January: YES on the TV-show prompt
  logs `[FATAL] Call to invalid or unregistered function at guest address
  0x84BABCB0` with `LR=0x84D1C2A0`. NO is safe.
- [CONFIRMED, generated code] `84D1C2A0` is the return address of a `bctrl`
  in the case-1 arm of an 8-way `bctr` switch: the arm loads the word at
  `+8` of the current entry into CTR and calls it, then treats `r3` as an
  integer result (compare with `0x7FFFFFFF`).
- [CONFIRMED, image] `84BABCB0` is stored once, at `.data:855FDE50`, in a run
  of stride-12 records `{fn, 1, 1}`: `855FDE44 -> 84BABCA8`,
  `855FDE50 -> 84BABCB0`, `855FDE5C -> 84BABCB8`.
- [CONFIRMED, image] The three targets are adjacent 8-byte bodies:
  `84BABCA8: li r3,0; b 84C11620`, `84BABCB0: li r3,1; b 84C11620`,
  `84BABCB8: li r3,2; b 84C11620`. Each starts right after the previous
  entry's unconditional `b`. `84BABCC0` (`mflr r12`) starts the next function.
- [CONFIRMED, Ghidra] All three decompile as complete functions, each returning one word of a three-word table
  (`85CE8E30`, `85CE8E34`, `85CE8E38`) through the shared tail at `84C11620`: real function starts, not
  mid-function labels. (No crash dump was written for the original fatal, so `crash_where.py` had nothing to
  symbolize; the runtime log gives the target and LR directly.)
- [CONFIRMED, generated registry] Only the first, `84BABCA8`, was registered.
  No generated code builds `84BABCB0` or `84BABCB8` with `lis`/`addi`.
- [CONFIRMED, runtime] With `84BABCB0` and `84BABCB8` listed in
  `pointer_funcs.toml` (8 bytes each), the same YES plays the show (studio
  host, "Big Game Preview", "Games of the Week" clips) for about four minutes
  and returns to the season schedule. 0 fatal lines, the game stays up.
- [CONFIRMED, image] `84BABCB8` is the structurally identical third entry of
  the same record run. It is not runtime-observed.
- [LIKELY] `tools/find_unregistered_funcs.py` run on this repository's
  current codegen lists `84BABCB0` in its `near` tier (a known function
  pointer within 16 bytes). That tier also lists 46 other addresses not yet
  registered here; none is runtime-observed, and this finding does not
  register them.

## Result

`84BABCB0` and `84BABCB8` are added to `port/config/pointer_funcs.toml`
(8 bytes each). The TV-show prompt can be answered YES.
