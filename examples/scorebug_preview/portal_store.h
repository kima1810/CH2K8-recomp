#pragma once

#include "portal_save.h"

#include <filesystem>

namespace legacy_portal {

// Each native save revision owns its own complete portal snapshot.
bool store_snapshot(const std::filesystem::path& profile, const SaveDigest& digest,
                    const Window& window);
std::optional<Window> load_snapshot(const std::filesystem::path& profile,
                                    const SaveDigest& digest);

}
