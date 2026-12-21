# Xbox modding DLL function inventory

This report covers every retail Xbox guest function the DLL binds or hooks. Addresses are specific to the supported ZMO-beta1 executable. Hooks replace dispatcher entries while retaining a callable original. Bindings resolve existing guest functions for direct calls. The identifiers are names used in this project and describe the observed role or the DLL callback.

- Historical test build of ch2k8-gameplay-mods.dll SHA-256: 6C1F933904F8A6A9D65398B70E7B90CB2341DECED5A50EA63A8AFF25106A83A2
- Target executable SHA-256: F326DE76D60FD778F730B72CF6E2149FADCD833AA09B4A2D0BE54583DDA134DE

Build and launch instructions are in the [DLL README](README.md). The [RPCS3 port plan](../../docs/RPCS3_PORT_PLAN.md#xbox-transfer-pipeline) includes additional Xbox functions discovered during research, including unhooked offseason callbacks, prospect generation, player-pool and save routines. The [scorebug findings](../../docs/findings/2026-11-19-scorebug-elements.md) and the match-rule findings linked in the README record the corresponding rendering and gameplay evidence.

| Xbox address | Use | DLL callback or bound name | Original function variable | Source |
| --- | --- | --- | --- | --- |
| 0x84743D00 | bind | recruiting_school_count |  | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84743D00 | bind | count_schools |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84743D98 | bind | recruiting_school_at |  | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84743D98 | bind | school_at_index |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84746438 | bind | measure_string |  | [scorebug_preview.cpp](scorebug_preview.cpp) |
| 0x84764550 | bind | sub_84764550 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84764D38 | bind | sub_84764D38 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84764FC8 | hook | patch_sub_84764FC8 | __imp__sub_84764FC8 | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x847CFAB8 | bind | sub_847CFAB8 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x847DC530 | hook | options | original_options | [scorebug_preview.cpp](scorebug_preview.cpp) |
| 0x847E3418 | hook | show_portal_recruiting | advance_offseason_screen | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84863460 | bind | copy_string |  | [scorebug_preview.cpp](scorebug_preview.cpp) |
| 0x848635D8 | bind | make_portal_string |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x848635D8 | bind | __imp__sub_848635D8 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x848635D8 | bind | make_string |  | [scorebug_preview.cpp](scorebug_preview.cpp) |
| 0x848638D0 | bind | __imp__sub_848638D0 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x848AAC20 | hook | apply_dribble_rules | initialize_dribble_tier | [match_rules.cpp](match_rules.cpp) |
| 0x848AEC08 | bind | sub_848AEC08 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84A06F98 | hook | apply_match_rules | initialize_timers | [match_rules.cpp](match_rules.cpp) |
| 0x84B84208 | hook | apply_court_rules | initialize_court | [match_rules.cpp](match_rules.cpp) |
| 0x84BCBF40 | bind | legacy_save_size |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BCBFF0 | hook | snapshot_legacy_save | save_legacy | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BCC168 | hook | inspect_legacy_load | load_legacy | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BD5EF0 | hook | portal_offer_calendar | recruiting_dates_closed | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BD6F68 | bind | user_school_index |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BE1870 | hook | inspect_generated_transfers | generate_transfers | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BE1C18 | hook | sign_recruits_without_portal_duplicates | sign_native_recruits | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BE7BC8 | hook | reconcile_portal_transfers | reconcile_transfers | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BE7C98 | hook | verify_portal_membership | finalize_native_transfers | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BE8048 | hook | inspect_restored_transfers | restore_transfers | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BE8108 | hook | offer_cpu_scholarships | score_transfer_schools | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BEFB00 | bind | find_recruit_interest |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BF0580 | bind | add_recruit_interest |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BF07C0 | bind | clear_prospect_interest |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84BF1E90 | bind | committed_school |  | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84C8AE90 | hook | transfer_card_class | recruit_class_text | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84C8B8E8 | hook | transfer_list_class | recruit_list_class_text | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84CF4750 | hook | transfer_evaluation | evaluate_player | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84CF4758 | hook | freshmen_draft_threshold | draft_evaluation | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84CF6950 | hook | allocate_unoccupied_player | take_player_slot | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84CFC970 | hook | skilled_big_rating | roll_rating | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84D004E8 | hook | recruit_height | initialize_height | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84D02E40 | hook | international_tier | is_international | [legacy_recruiting.cpp](legacy_recruiting.cpp) |
| 0x84D0BFD0 | hook | transfer_eligibility | add_to_school | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84D23B80 | hook | patch_sub_84D23B80 | __imp__sub_84D23B80 | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84D27690 | hook | scene | original_scene | [scorebug_preview.cpp](scorebug_preview.cpp) |
| 0x84D2DBE8 | bind | sub_84D2DBE8 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84D2DC20 | hook | patch_sub_84D2DC20 | __imp__sub_84D2DC20 | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84D36C60 | bind | sub_84D36C60 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84D44240 | hook | patch_sub_84D44240 | __imp__sub_84D44240 | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84D54950 | hook | transfer_chance | transfer_rng | [legacy_transfers.cpp](legacy_transfers.cpp) |
| 0x84D5E978 | bind | sub_84D5E978 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |
| 0x84D5EA28 | bind | sub_84D5EA28 |  | [scorebug_elements.cpp](scorebug_elements.cpp) |

The prior experimental build initialized on stock Xbox assets. The current review still requires an end-to-end offseason, scholarship, transfer and save/reload playtest.
