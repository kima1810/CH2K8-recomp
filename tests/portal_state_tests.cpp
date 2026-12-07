#include "../examples/scorebug_preview/portal_save.h"
#include "../examples/scorebug_preview/portal_prospect.h"
#include "../examples/scorebug_preview/portal_signing.h"

#ifdef _WIN32
#include "../examples/scorebug_preview/portal_store.h"
#endif

int main(int argc, char** argv) {
    using legacy_portal::Window;
    Window window;
    if (!window.admit(0, 1) || window.admit(0, 2) || !window.admit(2, 1))
        return 1;
    if (!window.bind(0, 0) || window.bind(2, 0) || window.commit(0, 1))
        return 2;
    if (!window.commit(0, 3) || !window.cancel(0) || window.confirm_signing(0, 3))
        return 3;
    if (!window.commit(0, 3) || !window.confirm_signing(0, 3) ||
        window.confirm_signing(0, 3) || window.commit(0, 4))
        return 4;

    const auto restored = Window::restore(window.records());
    if (!restored || !restored->lookup(0) || !restored->lookup(0)->signed_player ||
        restored->lookup(0)->player != 0 || restored->lookup(0)->destination != 3)
        return 5;

    auto invalid = window.records();
    invalid[1].prospect = 0;
    if (Window::restore(invalid)) return 6;
    invalid[1].prospect.reset();
    invalid[1].destination = 9;
    if (Window::restore(invalid)) return 7;

    Window full;
    for (uint32_t index = 0; index < Window::Capacity; ++index) {
        if (!full.admit(index, 1)) return 8;
    }
    if (full.admit(static_cast<uint32_t>(Window::Capacity), 1)) return 9;

    legacy_portal::SaveDigest digest{};
    digest[0] = 42;
    const auto save = legacy_portal::encode_save(window, digest);
    const auto loaded = legacy_portal::decode_save(save, digest);
    if (!loaded || legacy_portal::encode_save(*loaded, digest) != save ||
        !loaded->lookup(0) || !loaded->lookup(0)->signed_player)
        return 10;
    auto other_digest = digest;
    other_digest.back() = 1;
    if (legacy_portal::decode_save(save, other_digest)) return 11;
    if (legacy_portal::decode_save(std::span{save}.first(save.size() - 1), digest))
        return 12;
    auto corrupt = save;
    corrupt.back() = 8;
    if (legacy_portal::decode_save(corrupt, digest)) return 13;
    corrupt = save;
    corrupt[3] = 2;
    if (legacy_portal::decode_save(corrupt, digest)) return 14;
#ifdef _WIN32
    if (argc != 2) return 15;
    const auto profile = std::filesystem::path{argv[1]};
    if (!legacy_portal::store_snapshot(profile, digest, window)) return 16;
    const auto snapshot = legacy_portal::load_snapshot(profile, digest);
    if (!snapshot || legacy_portal::encode_save(*snapshot, digest) != save ||
        legacy_portal::load_snapshot(profile, other_digest))
        return 17;
    Window empty;
    if (!legacy_portal::store_snapshot(profile, digest, empty)) return 18;
    const auto replaced = legacy_portal::load_snapshot(profile, digest);
    if (!replaced || !replaced->records().empty()) return 19;
#endif
    std::array<uint8_t, legacy_portal::ProspectSize> prospect;
    prospect.fill(0xaa);
    std::array<uint8_t, legacy_portal::PlayerProfileSize> player{};
    player[0] = 0x12;
    player[7] = 0x34;
    player[35] = 0x63;
    player[42] = 81;
    player[43] = 4;
    player[44] = 0x20;
    player[45] = 0x08; // 8200
    if (!legacy_portal::project_prospect(prospect, player) ||
        prospect[0] != 0x12 || prospect[7] != 0x34 || prospect[8] != 82 ||
        prospect[45] != 0xaa || prospect[64] != 0xca ||
        prospect[67] != 0xd1 || prospect[70] != 0xa3 || prospect[71] != 0x1a)
        return 20;
    const auto before = prospect;
    player[43] = 5;
    if (legacy_portal::project_prospect(prospect, player) || prospect != before)
        return 21;

    using legacy_portal::SigningReadiness;
    std::array<uint8_t, legacy_portal::SchoolSigningFieldsSize> source{};
    std::array<uint8_t, legacy_portal::SchoolSigningFieldsSize> destination{};
    source[345] = 1;
    source[63] = 42;
    destination[680] = 0x19;
    if (legacy_portal::check_signing(42, source, destination) != SigningReadiness::Ready ||
        legacy_portal::check_signing(42, source, destination, 1) != SigningReadiness::NoScholarship)
        return 22;
    destination[345] = 18;
    if (legacy_portal::check_signing(42, source, destination) != SigningReadiness::NoRosterSpace)
        return 23;
    destination[345] = 1;
    destination[63] = 42;
    if (legacy_portal::check_signing(42, source, destination) != SigningReadiness::InvalidMembership)
        return 24;
    source[345] = 0;
    if (legacy_portal::check_signing(42, source, destination) != SigningReadiness::AlreadyMoved)
        return 25;

    Window recruiting;
    std::array<uint8_t, legacy_portal::ProspectSize> new_prospect{};
    if (!recruiting.admit(12, 3) || !recruiting.admit(13, 3)) return 26;
    if (legacy_portal::publish_prospect(recruiting, 12, 8, new_prospect, player) ||
        recruiting.lookup(8) || new_prospect[0])
        return 27;
    player[43] = 4;
    if (!legacy_portal::publish_prospect(recruiting, 12, 8, new_prospect, player) ||
        !recruiting.lookup(8) || recruiting.lookup(8)->player != 12 || new_prospect[0] != 0x12)
        return 28;
    player[0] = 0x55;
    if (legacy_portal::publish_prospect(recruiting, 13, 8, new_prospect, player) ||
        new_prospect[0] != 0x12)
        return 29;

    using legacy_portal::ProspectUse;
    std::array<uint8_t, legacy_portal::ProspectSize> occupancy{};
    if (legacy_portal::inspect_prospect_slot(occupancy) != ProspectUse::Linked) return 30;
    occupancy[74] = occupancy[75] = 0xff;
    if (legacy_portal::inspect_prospect_slot(occupancy) != ProspectUse::Unclaimed) return 31;
    occupancy[45] = 1;
    if (legacy_portal::inspect_prospect_slot(occupancy) != ProspectUse::Open) return 32;
    occupancy[64] = 0x80;
    if (legacy_portal::inspect_prospect_slot(occupancy) != ProspectUse::Linked) return 33;
    occupancy[64] = 0;
    occupancy[45] = 4;
    if (legacy_portal::inspect_prospect_slot(occupancy) != ProspectUse::Linked) return 34;
    occupancy[45] = 2;
    if (legacy_portal::inspect_prospect_slot(occupancy) != ProspectUse::Unknown) return 35;

    source[345] = 2;
    source[67] = 43;
    destination[345] = 0;
    const std::array requests{
        legacy_portal::SigningRequest{42, source, destination},
        legacy_portal::SigningRequest{43, source, destination},
        legacy_portal::SigningRequest{42, source, destination},
    };
    const std::vector expected{SigningReadiness::Ready,
        SigningReadiness::NoScholarship, SigningReadiness::InvalidMembership};
    if (legacy_portal::plan_signings(requests) != expected) return 36;
    const std::array with_stock{
        legacy_portal::SigningRequest{44, source, destination, true},
        legacy_portal::SigningRequest{42, source, destination},
    };
    if (legacy_portal::plan_signings(with_stock)[1] != SigningReadiness::NoScholarship)
        return 37;
    player[0] = 0x12;
    if (legacy_portal::matches_portal_prospect(new_prospect, player)) return 38;
    new_prospect[legacy_portal::ProspectFlagsOffset] |= legacy_portal::PortalProspectFlag;
    if (!legacy_portal::matches_portal_prospect(new_prospect, player)) return 39;
    player[35] = 0;
    if (legacy_portal::matches_portal_prospect(new_prospect, player)) return 40;
    if (legacy_portal::transfer_class_label(6, false) != u"TR JR" ||
        legacy_portal::transfer_class_label(5, true) != u"TR SO (RS)" ||
        legacy_portal::transfer_class_label(6, false, false) != u"JR" ||
        legacy_portal::transfer_class_label(5, true, false) != u"SO (RS)" ||
        !legacy_portal::transfer_class_label(3, false).empty())
        return 41;
}
