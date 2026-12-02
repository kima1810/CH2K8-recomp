#include "portal_prospect.h"

#include <algorithm>
#include <array>

namespace legacy_portal {
namespace {

struct Rating {
    uint8_t prospect_offset;
    uint8_t player_offset;
    uint8_t minimum = 35;
};

// Inverse of the Xbox prospect-to-player rating writes at 84D00870.
constexpr std::array Ratings{
    Rating{8, 44}, Rating{9, 46}, Rating{10, 48}, Rating{11, 50},
    Rating{12, 52}, Rating{13, 54}, Rating{14, 62}, Rating{15, 64},
    Rating{16, 88}, Rating{17, 68}, Rating{18, 70}, Rating{19, 76},
    Rating{20, 78}, Rating{21, 80}, Rating{22, 72}, Rating{23, 74},
    Rating{24, 82}, Rating{25, 66}, Rating{26, 100}, Rating{27, 84},
    Rating{28, 86}, Rating{31, 90, 0}, Rating{37, 94}, Rating{38, 96},
    Rating{39, 56}, Rating{40, 58}, Rating{41, 92}, Rating{42, 98},
};

uint16_t read_half(std::span<const uint8_t> bytes, size_t offset) {
    return static_cast<uint16_t>((uint32_t{bytes[offset]} << 8) | bytes[offset + 1]);
}

void replace_bits(std::span<uint8_t, 4> bytes, uint32_t mask, uint32_t bits) {
    uint32_t value = 0;
    for (const auto byte : bytes)
        value = (value << 8) | byte;
    value = (value & ~mask) | (bits & mask);
    for (size_t index = 0; index < bytes.size(); ++index)
        bytes[index] = static_cast<uint8_t>(value >> ((3 - index) * 8));
}

}

ProspectUse inspect_prospect_slot(std::span<const uint8_t, ProspectSize> prospect) {
    constexpr uint8_t Listed = 1;
    constexpr uint8_t Retained = 4;
    constexpr uint8_t Committed = 0x80;
    const auto flags = prospect[ProspectFlagsOffset];
    if ((flags & (Retained | PortalProspectFlag)) || (prospect[64] & Committed) ||
        read_half(prospect, 74) != 0xffffu)
        return ProspectUse::Linked;
    if (flags & Listed) return ProspectUse::Open;
    if (flags != 0) return ProspectUse::Unknown;
    return ProspectUse::Unclaimed;
}

bool matches_portal_prospect(std::span<const uint8_t, ProspectSize> prospect,
                             std::span<const uint8_t, PlayerProfileSize> player) {
    if (!(prospect[ProspectFlagsOffset] & PortalProspectFlag)) return false;
    const auto position = (prospect[64] >> 4) & 7;
    const auto height = prospect[67] & 0x7f;
    const auto hometown = (read_half(prospect, 70) >> 3) & 0x3ff;
    return position == player[43] && height == player[42] &&
           hometown == read_half(player, 34) &&
           std::ranges::equal(prospect.first<8>(), player.first<8>());
}

std::u16string_view transfer_class_label(uint32_t player_class, bool redshirt, bool in_portal) {
    constexpr std::u16string_view Labels[] = {u"TR FR", u"TR SO", u"TR JR", u"TR SR"};
    constexpr std::u16string_view RedshirtLabels[] = {
        u"TR FR (RS)", u"TR SO (RS)", u"TR JR (RS)", u"TR SR (RS)"};
    if (player_class < 4 || player_class > 7) return {};
    const auto label = (redshirt ? RedshirtLabels : Labels)[player_class - 4];
    return in_portal ? label : label.substr(3);
}

bool project_prospect(std::span<uint8_t, ProspectSize> prospect,
                      std::span<const uint8_t, PlayerProfileSize> player) {
    const uint32_t position = player[43];
    const uint32_t height = player[42];
    const uint32_t hometown = read_half(player, 34);
    if (position > 4 || !height || height > 127 || hometown > 1023)
        return false;

    // The stock conversion at 84D01130 copies both name words verbatim.
    std::ranges::copy(player.first<8>(), prospect.begin());
    replace_bits(prospect.subspan<64, 4>(), 0x7000007fu, (position << 28) | height);
    replace_bits(prospect.subspan<68, 4>(), 0x1ff8u, hometown << 3);
    for (const auto rating : Ratings) {
        const auto points = static_cast<int>(read_half(player, rating.player_offset));
        prospect[rating.prospect_offset] = static_cast<uint8_t>(
            std::clamp((points + 50) / 100, static_cast<int>(rating.minimum), 99));
    }
    return true;
}

bool publish_prospect(Window& window, uint32_t roster_player, uint32_t slot,
                      std::span<uint8_t, ProspectSize> prospect,
                      std::span<const uint8_t, PlayerProfileSize> player) {
    std::array<uint8_t, ProspectSize> prepared;
    std::ranges::copy(prospect, prepared.begin());
    if (!project_prospect(prepared, player) || !window.bind(roster_player, slot))
        return false;
    std::ranges::copy(prepared, prospect.begin());
    return true;
}

}
