#pragma once

#include "portal_state.h"

#include <array>
#include <span>

namespace legacy_portal {

// Digest of the matching native Legacy save, supplied by the save adapter.
// A profile can contain several saves and several revisions of the same save.
using SaveDigest = std::array<uint8_t, 32>;

std::vector<uint8_t> encode_save(const Window& window, const SaveDigest& digest);
std::optional<Window> decode_save(std::span<const uint8_t> bytes, const SaveDigest& digest);

}
