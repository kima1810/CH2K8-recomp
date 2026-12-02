#include "portal_signing.h"

#include <unordered_map>
#include <unordered_set>

namespace legacy_portal {
namespace {

constexpr size_t RosterCapacity = 18;
constexpr size_t RosterOffset = 60;
constexpr size_t RosterCountOffset = 344;
constexpr size_t ScholarshipOffset = 680;

uint32_t read_be(std::span<const uint8_t> bytes) {
    uint32_t value = 0;
    for (const auto byte : bytes)
        value = (value << 8) | byte;
    return value;
}

unsigned memberships(std::span<const uint8_t> school, size_t count, uint32_t player) {
    unsigned matches = 0;
    for (size_t index = 0; index < count; ++index) {
        if (read_be(school.subspan(RosterOffset + index * 4, 4)) == player)
            ++matches;
    }
    return matches;
}

}

SigningReadiness check_signing(uint32_t player,
    std::span<const uint8_t, SchoolSigningFieldsSize> source,
    std::span<const uint8_t, SchoolSigningFieldsSize> destination,
    unsigned reservations) {
    const auto source_count = read_be(source.subspan<RosterCountOffset, 2>());
    const auto destination_count = read_be(destination.subspan<RosterCountOffset, 2>());
    if (!player || source.data() == destination.data() ||
        source_count > RosterCapacity || destination_count > RosterCapacity)
        return SigningReadiness::InvalidMembership;
    const auto at_source = memberships(source, source_count, player);
    const auto at_destination = memberships(destination, destination_count, player);
    if (!at_source && at_destination == 1) return SigningReadiness::AlreadyMoved;
    if (at_source != 1 || at_destination) return SigningReadiness::InvalidMembership;
    if (reservations >= RosterCapacity - destination_count)
        return SigningReadiness::NoRosterSpace;
    const auto open_scholarships = destination[ScholarshipOffset] >> 4;
    if (reservations >= static_cast<unsigned>(open_scholarships))
        return SigningReadiness::NoScholarship;
    return SigningReadiness::Ready;
}

std::vector<SigningReadiness> plan_signings(std::span<const SigningRequest> requests) {
    std::unordered_map<const uint8_t*, unsigned> reservations;
    std::unordered_set<uint32_t> players;
    std::vector<SigningReadiness> results;
    results.reserve(requests.size());
    for (const auto& request : requests) {
        if (!players.insert(request.player).second) {
            results.push_back(SigningReadiness::InvalidMembership);
            continue;
        }
        auto& reserved = reservations[request.destination.data()];
        const auto readiness = check_signing(request.player, request.source,
                                             request.destination, reserved);
        if (readiness == SigningReadiness::Ready ||
            (request.stock_assignment && readiness != SigningReadiness::AlreadyMoved))
            ++reserved;
        results.push_back(readiness);
    }
    return results;
}

}
