#pragma once

#include <cstdint>
#include <span>

namespace legacy_portal {

inline constexpr size_t ProspectSize = 216;
inline constexpr size_t PlayerProfileSize = 144;

// Overlay the college player's verified Xbox fields onto a native prospect
// slot. The caller owns slot creation, recruiting flags and lifetime.
bool project_prospect(std::span<uint8_t, ProspectSize> prospect,
                      std::span<const uint8_t, PlayerProfileSize> player);

}
