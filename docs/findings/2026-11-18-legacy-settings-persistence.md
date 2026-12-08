# Legacy settings persistence: Injuries

Answers the persistence part of the injuries/fatigue item in
[2026-11-11 modloader integration](2026-11-11-ravensfan-modloader-integration.md)
("mode ownership, settings writers and persistence still need tracing").

## Result

- [CONFIRMED, save diff + control] A Legacy save keeps its own copy of the
  Injuries setting. Inside a Legacy, turning Injuries Off in the Gameplay
  options and saving changed byte `0x1B` of `Legacy1.FXG` from `01` to `00`.
  This byte is in the save header, before the embedded roster at `+0x438`.
- [CONFIRMED, save diff] `Settings.STG` and `User.USR` were byte-identical
  before and after. Changing the setting inside a Legacy does not touch the
  global settings file.
- [CONFIRMED, control] The other 317 changed byte runs in that save (all inside
  the embedded roster) are not caused by the setting. Loading the same
  before-save and saving it again with nothing changed reproduces all 317 at the
  same offsets, plus 82 more. Byte `0x1B` is the only offset that changes with
  the setting and not in the control.
- [LIKELY] So while a Legacy is active, the global settings block (`8565CC80`;
  Injuries `8565CC98`, getter `84818388`) is filled from the Legacy save, and the
  `Settings.STG` copy is only the default for new games. The load path was not
  traced.

## Method

1. Create a Legacy and save it (the before-save).
2. Open the Gameplay options inside the Legacy, set Injuries Off, back out and
   save again.
3. Compare both saves byte by byte.
4. Control: load a fresh copy of the before-save, change nothing, save, and
   compare with the before-save.

## Limits

- Only Injuries was toggled. Fatigue is assumed to work the same way (same
  block, getter `84818398`) but was not tested.
- No code path was traced. This is a save diff, not a writer trace.
