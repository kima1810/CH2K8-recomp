#pragma once

#include "portal_state.h"

#include <cstdint>
#include <span>
#include <string_view>

namespace legacy_portal {

inline constexpr size_t ProspectSize = 216;
inline constexpr size_t PlayerProfileSize = 144;
inline constexpr size_t ProspectFlagsOffset = 45;
inline constexpr uint8_t PortalProspectFlag = 0x80;

enum class ProspectUse { Open, Linked, Unclaimed, Unknown };

ProspectUse inspect_prospect_slot(std::span<const uint8_t, ProspectSize> prospect);
bool matches_portal_prospect(std::span<const uint8_t, ProspectSize> prospect,
                             std::span<const uint8_t, PlayerProfileSize> player);
std::u16string_view transfer_class_label(uint32_t player_class, bool redshirt, bool in_portal = true);

// Overlay the college player's verified Xbox fields onto a native prospect
// slot. The caller owns slot creation, recruiting flags and lifetime.
bool project_prospect(std::span<uint8_t, ProspectSize> prospect,
                      std::span<const uint8_t, PlayerProfileSize> player);

// Publish into a slot reserved and initialized by the Xbox recruiting adapter.
// If the projection or binding fails, the native record remains intact.
bool publish_prospect(Window& window, uint32_t roster_player, uint32_t slot,
                      std::span<uint8_t, ProspectSize> prospect,
                      std::span<const uint8_t, PlayerProfileSize> player);

}
