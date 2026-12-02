#pragma once

#include <cstdint>
#include <span>
#include <vector>

namespace legacy_portal {

inline constexpr size_t SchoolSigningFieldsSize = 684;

enum class SigningReadiness {
    Ready,
    AlreadyMoved,
    InvalidMembership,
    NoRosterSpace,
    NoScholarship,
};

// Source and destination are the Xbox roster fields, in guest byte order.
// Reservations count earlier admissions to this school in the same batch.
SigningReadiness check_signing(uint32_t player,
    std::span<const uint8_t, SchoolSigningFieldsSize> source,
    std::span<const uint8_t, SchoolSigningFieldsSize> destination,
    unsigned reservations = 0);

using SchoolSigningFields = std::span<const uint8_t, SchoolSigningFieldsSize>;

struct SigningRequest {
    uint32_t player;
    SchoolSigningFields source;
    SchoolSigningFields destination;
    bool stock_assignment = false;
};

// Supply stock assignments first, then portal requests in native evaluation
// order. Existing assignments reserve capacity even if the portal would reject them.
std::vector<SigningReadiness> plan_signings(std::span<const SigningRequest> requests);

}
