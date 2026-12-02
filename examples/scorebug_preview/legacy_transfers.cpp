#include "scorebug_patch.h"
#include "portal_prospect.h"
#include "portal_signing.h"
#include "portal_store.h"

#include <bcrypt.h>
#include <fstream>
#include <nlohmann/json.hpp>
#include <rex/logging.h>
#include <stdexcept>

namespace {
enum class Frequency { Stock, More, MuchMore, Maximum, MaximumLoose, Extreme };

Frequency frequency = Frequency::Stock;
float unhappiness_threshold = 0;
bool immediate_eligibility = false;
bool portal_diagnostics = false;
PPCFunc* transfer_rng = nullptr;
PPCFunc* evaluate_player = nullptr;
PPCFunc* add_to_school = nullptr;
PPCFunc* generate_transfers = nullptr;
PPCFunc* restore_transfers = nullptr;
PPCFunc* save_legacy = nullptr;
PPCFunc* load_legacy = nullptr;
PPCFunc* legacy_save_size = nullptr;
std::filesystem::path portal_profile;

bool readable_guest_range(const uint8_t* base, uint32_t address, size_t size) {
    if (!address || uint64_t{address} + size > (uint64_t{1} << 32)) return false;
    const auto* buffer = base + address;
    for (size_t checked = 0; checked < size;) {
        MEMORY_BASIC_INFORMATION region{};
        if (!VirtualQuery(buffer + checked, &region, sizeof(region)) ||
            region.State != MEM_COMMIT || (region.Protect & (PAGE_GUARD | PAGE_NOACCESS)))
            return false;
        const auto end = reinterpret_cast<uintptr_t>(region.BaseAddress) + region.RegionSize;
        checked = end - reinterpret_cast<uintptr_t>(buffer);
    }
    return true;
}

std::optional<legacy_portal::Window> inspect_portal_candidates(
    const uint8_t* base, const char* stage, bool allow_assignments) {
    constexpr uint32_t Queue = 0x85C879A0;
    constexpr uint32_t Count = 0x85C88C6C;
    constexpr uint32_t RowSize = 12;
    // The stock transfer serializer rebases all three pointers against this
    // roster base before storing the queue.
    constexpr uint32_t RosterBasePointer = 0x84F993FC;
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto count = scorebug::read_word(base, Count);
    if ((!roster && count) || count > legacy_portal::Window::Capacity) {
        REXLOG_WARN("Legacy portal: transfer queue cannot be inspected ({} rows)", count);
        return std::nullopt;
    }

    legacy_portal::Window window;
    uint32_t rejected = 0;
    uint32_t assigned = 0;
    std::vector<legacy_portal::SigningRequest> signings;
    for (uint32_t index = 0; index < count; ++index) {
        const auto row = Queue + index * RowSize;
        const auto player = scorebug::read_word(base, row);
        const auto source = scorebug::read_word(base, row + 4);
        const auto destination = scorebug::read_word(base, row + 8);
        if (!player || !source || (destination && (!allow_assignments || destination == source)) ||
            !window.admit(player - roster, source - roster)) {
            ++rejected;
            continue;
        }
        if (destination) {
            ++assigned;
            constexpr auto SchoolSize = legacy_portal::SchoolSigningFieldsSize;
            if (!readable_guest_range(base, source, SchoolSize) ||
                !readable_guest_range(base, destination, SchoolSize))
                continue;
            signings.push_back({player,
                std::span<const uint8_t, SchoolSize>{base + source, SchoolSize},
                std::span<const uint8_t, SchoolSize>{base + destination, SchoolSize}});
        }
    }
    REXLOG_INFO("Legacy portal queue after {}: {} valid rows, {} assigned, {} rejected",
                stage, window.records().size(), assigned, rejected);
    if (assigned) {
        const auto plan = legacy_portal::plan_signings(signings);
        REXLOG_INFO("Legacy portal assignments: {} have room to sign, {} already moved",
                    std::ranges::count(plan, legacy_portal::SigningReadiness::Ready),
                    std::ranges::count(plan, legacy_portal::SigningReadiness::AlreadyMoved));
    }
    if (rejected) return std::nullopt;
    return window;
}

void inspect_generated_transfers(PPCContext& ctx, uint8_t* base) {
    generate_transfers(ctx, base);
    try {
        const auto window = inspect_portal_candidates(base, "generation", false);
        if (!window || window->records().empty()) return;

        constexpr uint32_t RosterBasePointer = 0x84F993FC;
        constexpr uint32_t ProspectCountOffset = 72;
        constexpr uint32_t ProspectArrayOffset = 76;
        constexpr uint32_t MaxProspects = 16000;
        const auto roster = scorebug::read_word(base, RosterBasePointer);
        if (!readable_guest_range(base, roster, ProspectArrayOffset + 4)) return;
        const auto count = scorebug::read_word(base, roster + ProspectCountOffset);
        const auto array = scorebug::read_word(base, roster + ProspectArrayOffset);
        constexpr auto Stride = legacy_portal::ProspectSize;
        if (count > MaxProspects || !readable_guest_range(base, array, count * Stride))
            return;

        uint32_t unclaimed = 0;
        for (uint32_t index = 0; index < count; ++index) {
            const auto row = std::span<const uint8_t, Stride>{base + array + index * Stride, Stride};
            if (legacy_portal::inspect_prospect_slot(row) == legacy_portal::ProspectUse::Unclaimed)
                ++unclaimed;
        }
        REXLOG_INFO("Legacy portal: {} of {} prospects lack flags or an interest link",
                    unclaimed, count);
    } catch (...) {
        REXLOG_WARN("Legacy portal: could not inspect generated candidates");
    }
}

void inspect_restored_transfers(PPCContext& ctx, uint8_t* base) {
    restore_transfers(ctx, base);
    try {
        inspect_portal_candidates(base, "queue restore", true);
    } catch (...) {
        REXLOG_WARN("Legacy portal: could not inspect restored candidates");
    }
}

std::optional<legacy_portal::SaveDigest> legacy_digest(PPCContext& ctx, uint8_t* base,
                                                        uint32_t address) {
    if (!address) return std::nullopt;
    const auto saved = ctx;
    legacy_save_size(ctx, base);
    const auto size = ctx.r3.u32;
    ctx = saved;
    constexpr uint32_t MaxLegacyBytes = 16 * 1024 * 1024;
    if (!size || size > MaxLegacyBytes || !readable_guest_range(base, address, size))
        return std::nullopt;

    auto* buffer = base + address;

    BCRYPT_ALG_HANDLE algorithm = nullptr;
    if (BCryptOpenAlgorithmProvider(&algorithm, BCRYPT_SHA256_ALGORITHM, nullptr, 0) < 0)
        return std::nullopt;
    legacy_portal::SaveDigest digest;
    const auto status = BCryptHash(algorithm, nullptr, 0, buffer, size,
                                   digest.data(), static_cast<ULONG>(digest.size()));
    BCryptCloseAlgorithmProvider(algorithm, 0);
    if (status < 0) return std::nullopt;
    return digest;
}

void snapshot_legacy_save(PPCContext& ctx, uint8_t* base) {
    const auto buffer = ctx.r3.u32;
    save_legacy(ctx, base);
    try {
        const auto window = inspect_portal_candidates(base, "serialization", true);
        if (!window || window->records().empty()) return;
        const auto digest = legacy_digest(ctx, base, buffer);
        if (!digest || !legacy_portal::store_snapshot(portal_profile, *digest, *window))
            REXLOG_WARN("Legacy portal: could not store candidate snapshot");
    } catch (...) {
        REXLOG_WARN("Legacy portal: candidate snapshot write failed");
    }
}

void inspect_legacy_load(PPCContext& ctx, uint8_t* base) {
    std::optional<legacy_portal::SaveDigest> digest;
    try {
        digest = legacy_digest(ctx, base, ctx.r3.u32);
    } catch (...) {
        REXLOG_WARN("Legacy portal: could not identify the native save");
    }
    load_legacy(ctx, base);
    if (!digest) return;
    try {
        const auto snapshot = legacy_portal::load_snapshot(portal_profile, *digest);
        if (snapshot)
            REXLOG_INFO("Legacy portal: matched saved snapshot ({} candidates)",
                        snapshot->records().size());
    } catch (...) {
        REXLOG_WARN("Legacy portal: candidate snapshot read failed");
    }
}

void transfer_chance(PPCContext& ctx, uint8_t* base) {
    const auto caller = ctx.lr;
    const auto state = ctx.r11.u32;
    transfer_rng(ctx, base);
    if (caller != 0x84BE1964 || state < 1 || state > 7) return;

    // The caller caps f31 and compares it with the original random draw.
    ctx.f31.f64 = frequency == Frequency::More || frequency == Frequency::MuchMore
        ? static_cast<float>(state) * static_cast<float>(ctx.f29.f64)
        : ctx.f30.f64;
}

float value_threshold() {
    switch (frequency) {
    case Frequency::MuchMore:
    case Frequency::MaximumLoose:
        return 1.0f;
    case Frequency::Extreme:
        return 3.0f;
    default:
        return 0.0f;
    }
}

void transfer_evaluation(PPCContext& ctx, uint8_t* base) {
    const auto caller = ctx.lr;
    evaluate_player(ctx, base);
    double stock = 0;
    double selected = 0;
    if (caller == 0x84BE1980) {
        stock = ctx.f26.f64;
        selected = value_threshold();
    } else if (caller == 0x84BDBCCC) {
        stock = ctx.f30.f64;
        selected = unhappiness_threshold;
    }
    if (stock > 0 && selected > 0)
        ctx.f1.f64 *= selected / stock;
}

void transfer_eligibility(PPCContext& ctx, uint8_t* base) {
    if (ctx.lr == 0x84BE7D48) {
        constexpr uint32_t EligibilityOffset = 132;
        constexpr uint32_t EligibilityMask = 0x18000;
        constexpr uint32_t TransferStatus = 0x10000;
        const auto field = ctx.r4.u32 + EligibilityOffset;
        const auto eligibility = scorebug::read_word(base, field);
        if ((eligibility & EligibilityMask) == TransferStatus)
            scorebug::write_word(base, field, eligibility & ~EligibilityMask);
    }
    add_to_school(ctx, base);
}
}

bool scorebug::load_transfer_rules(const std::filesystem::path& profile) {
    frequency = Frequency::Stock;
    unhappiness_threshold = 0;
    immediate_eligibility = false;
    portal_diagnostics = false;
    const auto path = profile / "chmod-legacy-transfers.json";
    if (!std::filesystem::exists(path)) return false;
    if (!std::filesystem::is_regular_file(path) || std::filesystem::file_size(path) > 1024)
        throw std::runtime_error("Invalid Legacy transfer rules file");

    nlohmann::json config;
    std::ifstream(path) >> config;
    if (!config.is_object() || !config.contains("version") ||
        !config["version"].is_number_integer() || config["version"] != 1)
        throw std::runtime_error("Expected Legacy transfer rules version 1");
    for (const auto& [name, value] : config.items()) {
        if (name == "version") continue;
        if (name == "frequency") {
            if (value == "stock") frequency = Frequency::Stock;
            else if (value == "more") frequency = Frequency::More;
            else if (value == "much_more") frequency = Frequency::MuchMore;
            else if (value == "maximum") frequency = Frequency::Maximum;
            else if (value == "maximum_loose") frequency = Frequency::MaximumLoose;
            else if (value == "extreme") frequency = Frequency::Extreme;
            else throw std::runtime_error("Unknown Legacy transfer frequency");
        } else if (name == "unhappiness") {
            if (value == "stock") unhappiness_threshold = 0;
            else if (value == "more") unhappiness_threshold = 0.65f;
            else if (value == "much_more") unhappiness_threshold = 1.0f;
            else throw std::runtime_error("Unknown Legacy unhappiness level");
        } else if (name == "immediate_eligibility") {
            if (!value.is_boolean())
                throw std::runtime_error("immediate_eligibility must be a boolean");
            immediate_eligibility = value.get<bool>();
        } else if (name == "portal_diagnostics") {
            if (!value.is_boolean())
                throw std::runtime_error("portal_diagnostics must be a boolean");
            portal_diagnostics = value.get<bool>();
        } else {
            throw std::runtime_error("Unknown Legacy transfer rule: " + name);
        }
    }
    if (portal_diagnostics) portal_profile = profile;
    return frequency != Frequency::Stock || unhappiness_threshold > 0 ||
           immediate_eligibility || portal_diagnostics;
}

bool scorebug::bind_transfer_rules(rex::runtime::FunctionDispatcher& dispatcher) {
    return (frequency == Frequency::Stock ||
            hook(dispatcher, 0x84D54950, transfer_chance, transfer_rng)) &&
           ((value_threshold() == 0 && unhappiness_threshold == 0) ||
            hook(dispatcher, 0x84CF4750, transfer_evaluation, evaluate_player)) &&
           (!immediate_eligibility ||
            hook(dispatcher, 0x84D0BFD0, transfer_eligibility, add_to_school)) &&
           (!portal_diagnostics ||
            (bind(dispatcher, 0x84BCBF40, legacy_save_size) &&
             hook(dispatcher, 0x84BE1870, inspect_generated_transfers, generate_transfers) &&
             hook(dispatcher, 0x84BE8048, inspect_restored_transfers, restore_transfers) &&
             hook(dispatcher, 0x84BCBFF0, snapshot_legacy_save, save_legacy) &&
             hook(dispatcher, 0x84BCC168, inspect_legacy_load, load_legacy)));
}
