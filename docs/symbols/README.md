# Xbox functions and hooks

## Profiling evidence

[symbols.csv](symbols.csv) records verified addresses and the evidence for each entry.
`CONFIRMED` describes the observed address/body/call relationship; it does not
assign an unverified engine purpose. Unknown routines retain `FUN_` names.

[hot_functions.csv](hot_functions.csv) catalogs eight recurring routines and their direct-call
neighborhood. Instruction-comment and vector-comment counts describe the
generated guest instructions, not retired native instructions or runtime call
frequency. Empty caller fields mean no direct caller was found by this tool;
indirect dispatch is outside that search.

Regenerate metadata into a new file for review:

```powershell
python tools/catalog_hot_functions.py port/generated/default 84723778 84723CC0 84724930 84725580 847262B8 84726920 847269E0 84DCB0C8 --output work/hot-functions-new.csv
```

Measured sample/call counts, normalized costs, correctness checks and scope are
in the [hot-function finding](../findings/2026-11-01-hot-functions-and-vector-pack.md).
Raw native profiles and generated game code remain ignored and local.

## Public hooks

Use [SDK metadata](../../sdk/hooks.json) for package IDs, operations and versions.
[Adding hooks](../../sdk/ADDING_HOOKS.md) covers ABI changes. After syncing the
Studio SDK, run `python tools/generate_mod_inventory.py` and review
[the generated C++ table](../../port/src/mod_hook_inventory.inc). Packaging copies
the registry to `docs/formats/hook_registry.json` for standalone launchers.

## Provider bindings

The [shared DLL](../../examples/scorebug_preview/README.md) uses these guest
addresses internally. A bind calls a guest function. A hook intercepts dispatch
and retains the original. Names describe local uses. Multiple names on one row
refer to the same address. These addresses do not confer public API support.

The handoff tested an executable with SHA-256
`F326DE76D60FD778F730B72CF6E2149FADCD833AA09B4A2D0BE54583DDA134DE`.
Rebuild for the actual executable. [Transfer research](../RPCS3_PORT_PLAN.md#xbox-transfer-pipeline)
also describes unhooked candidates. The experimental portal defaults off.
Test only on disposable profiles until progression and reload are verified.

| USA Xbox address | Calls and interceptions by source |
| --- | --- |
| 0x84743D00 | bind `recruiting_school_count` in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp)<br>bind `count_schools` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84743D98 | bind `recruiting_school_at` in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp)<br>bind `school_at_index` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84746438 | bind `measure_string` in [scorebug_preview.cpp](../../examples/scorebug_preview/scorebug_preview.cpp) |
| 0x84764550 | bind `sub_84764550` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84764D38 | bind `sub_84764D38` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84764FC8 | hook `patch_sub_84764FC8` (original `__imp__sub_84764FC8`) in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x847CFAB8 | bind `sub_847CFAB8` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x847DC530 | hook `options` (original `original_options`) in [scorebug_preview.cpp](../../examples/scorebug_preview/scorebug_preview.cpp) |
| 0x847E3418 | hook `show_portal_recruiting` (original `advance_offseason_screen`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84863460 | bind `copy_string` in [scorebug_preview.cpp](../../examples/scorebug_preview/scorebug_preview.cpp) |
| 0x848635D8 | bind `make_portal_string` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp)<br>bind `__imp__sub_848635D8` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp)<br>bind `make_string` in [scorebug_preview.cpp](../../examples/scorebug_preview/scorebug_preview.cpp) |
| 0x848638D0 | bind `__imp__sub_848638D0` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x848AAC20 | hook `apply_dribble_rules` (original `initialize_dribble_tier`) in [match_rules.cpp](../../examples/scorebug_preview/match_rules.cpp) |
| 0x848AEC08 | bind `sub_848AEC08` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84A06F98 | hook `apply_match_rules` (original `initialize_timers`) in [match_rules.cpp](../../examples/scorebug_preview/match_rules.cpp) |
| 0x84B84208 | hook `apply_court_rules` (original `initialize_court`) in [match_rules.cpp](../../examples/scorebug_preview/match_rules.cpp) |
| 0x84BCBF40 | bind `legacy_save_size` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BCBFF0 | hook `snapshot_legacy_save` (original `save_legacy`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BCC168 | hook `inspect_legacy_load` (original `load_legacy`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BD5EF0 | hook `portal_offer_calendar` (original `recruiting_dates_closed`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BD6F68 | bind `user_school_index` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BE1870 | hook `inspect_generated_transfers` (original `generate_transfers`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BE1C18 | hook `sign_recruits_without_portal_duplicates` (original `sign_native_recruits`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BE7BC8 | hook `reconcile_portal_transfers` (original `reconcile_transfers`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BE7C98 | hook `verify_portal_membership` (original `finalize_native_transfers`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BE8048 | hook `inspect_restored_transfers` (original `restore_transfers`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BE8108 | hook `offer_cpu_scholarships` (original `score_transfer_schools`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BEFB00 | bind `find_recruit_interest` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BF0580 | bind `add_recruit_interest` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BF07C0 | bind `clear_prospect_interest` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84BF1E90 | bind `committed_school` in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84C8AE90 | hook `transfer_card_class` (original `recruit_class_text`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84C8B8E8 | hook `transfer_list_class` (original `recruit_list_class_text`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84CF4750 | hook `transfer_evaluation` (original `evaluate_player`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84CF4758 | hook `freshmen_draft_threshold` (original `draft_evaluation`) in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp) |
| 0x84CF6950 | hook `allocate_unoccupied_player` (original `take_player_slot`) in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp) |
| 0x84CFC970 | hook `skilled_big_rating` (original `roll_rating`) in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp) |
| 0x84D004E8 | hook `recruit_height` (original `initialize_height`) in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp) |
| 0x84D02E40 | hook `international_tier` (original `is_international`) in [legacy_recruiting.cpp](../../examples/scorebug_preview/legacy_recruiting.cpp) |
| 0x84D0BFD0 | hook `transfer_eligibility` (original `add_to_school`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84D23B80 | hook `patch_sub_84D23B80` (original `__imp__sub_84D23B80`) in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84D27690 | hook `scene` (original `original_scene`) in [scorebug_preview.cpp](../../examples/scorebug_preview/scorebug_preview.cpp) |
| 0x84D2DBE8 | bind `sub_84D2DBE8` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84D2DC20 | hook `patch_sub_84D2DC20` (original `__imp__sub_84D2DC20`) in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84D36C60 | bind `sub_84D36C60` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84D44240 | hook `patch_sub_84D44240` (original `__imp__sub_84D44240`) in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84D54950 | hook `transfer_chance` (original `transfer_rng`) in [legacy_transfers.cpp](../../examples/scorebug_preview/legacy_transfers.cpp) |
| 0x84D5E978 | bind `sub_84D5E978` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
| 0x84D5EA28 | bind `sub_84D5EA28` in [scorebug_elements.cpp](../../examples/scorebug_preview/scorebug_elements.cpp) |
