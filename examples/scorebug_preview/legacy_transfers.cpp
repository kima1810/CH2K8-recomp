#include "scorebug_patch.h"
#include "portal_prospect.h"
#include "portal_signing.h"
#include "portal_store.h"

#include <bcrypt.h>
#include <fstream>
#include <mutex>
#include <nlohmann/json.hpp>
#include <rex/logging.h>
#include <rex/runtime.h>
#include <stdexcept>

namespace {
enum class Frequency { Stock, More, MuchMore, Maximum, MaximumLoose, Extreme };

Frequency frequency = Frequency::Stock;
float unhappiness_threshold = 0;
bool immediate_eligibility = false;
bool portal_diagnostics = false;
bool experimental_portal = false;
PPCFunc* transfer_rng = nullptr;
PPCFunc* evaluate_player = nullptr;
PPCFunc* add_to_school = nullptr;
PPCFunc* generate_transfers = nullptr;
PPCFunc* restore_transfers = nullptr;
PPCFunc* save_legacy = nullptr;
PPCFunc* load_legacy = nullptr;
PPCFunc* legacy_save_size = nullptr;
PPCFunc* reconcile_transfers = nullptr;
PPCFunc* finalize_native_transfers = nullptr;
PPCFunc* committed_school = nullptr;
PPCFunc* clear_prospect_interest = nullptr;
PPCFunc* sign_native_recruits = nullptr;
PPCFunc* advance_offseason_screen = nullptr;
PPCFunc* recruiting_dates_closed = nullptr;
PPCFunc* school_at_index = nullptr;
PPCFunc* count_schools = nullptr;
PPCFunc* recruit_class_text = nullptr;
PPCFunc* recruit_list_class_text = nullptr;
PPCFunc* make_portal_string = nullptr;
PPCFunc* score_transfer_schools = nullptr;
PPCFunc* user_school_index = nullptr;
PPCFunc* add_recruit_interest = nullptr;
PPCFunc* find_recruit_interest = nullptr;
std::filesystem::path portal_profile;
std::mutex portal_window_mutex;
legacy_portal::Window portal_window;
bool portal_screen_opened = false;
uint32_t portal_class_strings = 0;
struct PendingMove { uint32_t player, source, destination; };
std::array<PendingMove, legacy_portal::Window::Capacity> pending_moves{};
size_t pending_move_count = 0;
constexpr uint32_t RosterBasePointer = 0x84F993FC;
constexpr uint32_t Queue = 0x85C879A0;
constexpr uint32_t Count = 0x85C88C6C;
constexpr uint32_t RowSize = 12;
constexpr uint32_t InterestPool = 0x85C8C308;
constexpr uint32_t InterestNodeSize = 8;
constexpr uint32_t InterestNodeCount = 16000;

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

std::span<const uint8_t> prospect_table(const uint8_t* base, uint32_t roster) {
    constexpr uint32_t ProspectCountOffset = 72;
    constexpr uint32_t ProspectArrayOffset = 76;
    constexpr uint32_t MaxProspects = 16000;
    if (!readable_guest_range(base, roster, ProspectArrayOffset + 4)) return {};
    const auto count = scorebug::read_word(base, roster + ProspectCountOffset);
    const auto array = scorebug::read_word(base, roster + ProspectArrayOffset);
    const auto size = count * legacy_portal::ProspectSize;
    if (!count || count > MaxProspects || !readable_guest_range(base, array, size)) return {};
    return {base + array, size};
}

bool show_transfer_class(PPCContext& ctx, uint8_t* base) {
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    if (table.empty() || !ctx.r4.u32) return false;
    constexpr auto Stride = legacy_portal::ProspectSize;
    const auto offset = ctx.r4.u32 - static_cast<uint32_t>(table.data() - base);
    if (offset >= table.size() || offset % Stride) return false;
    const auto row = table.subspan(offset).first<Stride>();
    // Committing sets the stock commitment bit. Use the regular native label
    // from that point, and leave the original college player's class untouched.
    if (!(row[legacy_portal::ProspectFlagsOffset] & legacy_portal::PortalProspectFlag))
        return false;

    uint32_t text = 0;
    {
        const std::lock_guard lock(portal_window_mutex);
        const auto* candidate = portal_window.lookup(offset / Stride);
        if (!candidate) return false;
        const bool in_portal = !(row[64] & 0x80) && !candidate->destination && !candidate->signed_player;
        const auto player = roster + candidate->player;
        constexpr auto PlayerSize = legacy_portal::PlayerProfileSize;
        if (!readable_guest_range(base, player, PlayerSize) ||
            !legacy_portal::matches_portal_prospect(row,
                std::span<const uint8_t, PlayerSize>{base + player, PlayerSize}))
            return false;
        const auto packed = scorebug::read_word(base, player + 132);
        const auto player_class = (packed >> 17) & 0xf;
        const bool redshirt = ((packed >> 15) & 3) == 1;
        if (legacy_portal::transfer_class_label(player_class, redshirt).empty()) return false;
        constexpr uint32_t LabelSize = 24;
        if (!portal_class_strings) {
            auto* runtime = rex::Runtime::instance();
            if (!runtime || !runtime->memory()) return false;
            portal_class_strings = runtime->memory()->SystemHeapAlloc(16 * LabelSize);
            if (!portal_class_strings) return false;
            std::memset(base + portal_class_strings, 0, 16 * LabelSize);
            for (uint32_t index = 0; index < 16; ++index) {
                auto* target = base + portal_class_strings + index * LabelSize;
                for (auto ch : legacy_portal::transfer_class_label(
                         4 + index % 4, (index & 4) != 0, index < 8)) {
                    const auto word = std::byteswap(static_cast<uint16_t>(ch));
                    std::memcpy(target, &word, sizeof(word));
                    target += sizeof(word);
                }
            }
        }
        text = portal_class_strings +
               (player_class - 4 + (redshirt ? 4 : 0) + (in_portal ? 0 : 8)) * LabelSize;
    }
    const auto output = ctx.r3.u64;
    ctx.r4.u64 = text;
    make_portal_string(ctx, base);
    ctx.r3.u64 = output;
    return true;
}

void transfer_card_class(PPCContext& ctx, uint8_t* base) {
    if (!show_transfer_class(ctx, base)) recruit_class_text(ctx, base);
}

void transfer_list_class(PPCContext& ctx, uint8_t* base) {
    if (!show_transfer_class(ctx, base)) recruit_list_class_text(ctx, base);
}

bool matches_native_window(const uint8_t* base, const legacy_portal::Window& saved,
                           const legacy_portal::Window& native) {
    const auto& expected = saved.records();
    const auto& observed = native.records();
    if (expected.size() != observed.size()) return false;
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    for (size_t index = 0; index < expected.size(); ++index) {
        const auto& record = expected[index];
        if (record.player != observed[index].player || record.source != observed[index].source)
            return false;
        if (!record.prospect) continue;
        if (*record.prospect >= table.size() / legacy_portal::ProspectSize) return false;
        const auto player = roster + record.player;
        constexpr auto PlayerSize = legacy_portal::PlayerProfileSize;
        if (!readable_guest_range(base, player, PlayerSize)) return false;
        const auto row = table.subspan(*record.prospect * legacy_portal::ProspectSize)
                             .first<legacy_portal::ProspectSize>();
        if (!legacy_portal::matches_portal_prospect(row,
                std::span<const uint8_t, PlayerSize>{base + player, PlayerSize}))
            return false;
    }
    return true;
}

size_t recover_portal_prospects(const uint8_t* base, legacy_portal::Window& window) {
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    constexpr auto Stride = legacy_portal::ProspectSize;
    constexpr auto PlayerSize = legacy_portal::PlayerProfileSize;
    size_t recovered = 0;
    for (size_t slot = 0; slot < table.size() / Stride; ++slot) {
        const auto row = table.subspan(slot * Stride).first<Stride>();
        if (!(row[legacy_portal::ProspectFlagsOffset] & legacy_portal::PortalProspectFlag))
            continue;
        std::optional<uint32_t> match;
        for (const auto& candidate : window.records()) {
            const auto player = roster + candidate.player;
            if (!readable_guest_range(base, player, PlayerSize) ||
                !legacy_portal::matches_portal_prospect(row,
                    std::span<const uint8_t, PlayerSize>{base + player, PlayerSize}))
                continue;
            if (match) {
                match.reset();
                break;
            }
            match = candidate.player;
        }
        if (match && window.bind(*match, static_cast<uint32_t>(slot))) ++recovered;
    }
    return recovered;
}

void retire_portal_prospect(PPCContext& ctx, uint8_t* base, uint32_t prospect) {
    auto native = ctx;
    native.r3.u64 = prospect;
    clear_prospect_interest(native, base);
    base[prospect + legacy_portal::ProspectFlagsOffset] = 0;
    base[prospect + 64] &= 0x7f;
}

void sign_recruits_without_portal_duplicates(PPCContext& ctx, uint8_t* base) {
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    constexpr auto Stride = legacy_portal::ProspectSize;
    for (size_t offset = 0; offset < table.size(); offset += Stride) {
        const auto row = table.subspan(offset).first<Stride>();
        if (row[legacy_portal::ProspectFlagsOffset] & legacy_portal::PortalProspectFlag)
            retire_portal_prospect(ctx, base, static_cast<uint32_t>(row.data() - base));
    }
    sign_native_recruits(ctx, base);
}

void show_portal_recruiting(PPCContext& ctx, uint8_t* base) {
    constexpr uint32_t OffseasonAdvanceReturn = 0x8478C428;
    constexpr uint32_t IncomingTransferMenu = 0x8214F718;
    constexpr uint32_t RecruitingMenu = 0x82155CA0;
    if (ctx.lr == OffseasonAdvanceReturn && ctx.r4.u32 == IncomingTransferMenu) {
        const std::lock_guard lock(portal_window_mutex);
        if (!portal_screen_opened && std::ranges::any_of(portal_window.records(),
                [](const auto& candidate) { return candidate.prospect.has_value(); })) {
            portal_screen_opened = true;
            ctx.r4.u64 = RecruitingMenu;
        }
    }
    advance_offseason_screen(ctx, base);
}

void portal_offer_calendar(PPCContext& ctx, uint8_t* base) {
    constexpr uint32_t ScholarshipDateReturn = 0x84BF3914;
    const auto caller = ctx.lr;
    const auto prospect = ctx.r25.u32;
    const auto school = ctx.r27.u32;
    recruiting_dates_closed(ctx, base);
    if (caller != ScholarshipDateReturn) return;

    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    if (table.empty()) return;
    const auto first = static_cast<uint32_t>(table.data() - base);
    const auto offset = prospect - first;
    constexpr auto Stride = legacy_portal::ProspectSize;
    if (offset >= table.size() || offset % Stride) return;
    if (!(table[offset + legacy_portal::ProspectFlagsOffset] & legacy_portal::PortalProspectFlag))
        return;

    const std::lock_guard lock(portal_window_mutex);
    const auto* candidate = portal_window.lookup(offset / Stride);
    if (candidate)
        ctx.r3.u64 = portal_screen_opened && school != roster + candidate->source ? 0 : 1;
}

uint32_t best_portal_offer(const PPCContext& ctx, uint8_t* base, const uint8_t* prospect,
                           uint32_t player, uint32_t source) {
    constexpr auto SchoolSize = legacy_portal::SchoolSigningFieldsSize;
    if (!readable_guest_range(base, source, SchoolSize) ||
        !readable_guest_range(base, InterestPool, InterestNodeSize * InterestNodeCount))
        return 0;
    auto native = ctx;
    count_schools(native, base);
    const auto school_count = native.r3.u32;
    if (!school_count || school_count >= 32767) return 0;
    const auto read_half = [](const uint8_t* at) {
        return static_cast<uint16_t>((uint32_t{at[0]} << 8) | at[1]);
    };
    uint32_t node = read_half(prospect + 74);
    int best_score = -1;
    uint32_t best_school = 0;
    for (uint32_t visited = 0; node < InterestNodeCount && visited < school_count; ++visited) {
        const auto* record = base + InterestPool + node * InterestNodeSize;
        const auto school_index = read_half(record);
        const auto score = std::bit_cast<int16_t>(read_half(record + 4));
        if (record[7] && school_index < school_count && score > best_score) {
            native = ctx;
            native.r3.u64 = school_index;
            school_at_index(native, base);
            const auto candidate = native.r3.u32;
            if (candidate != source && readable_guest_range(base, candidate, SchoolSize) &&
                legacy_portal::check_signing(player,
                    legacy_portal::SchoolSigningFields{base + source, SchoolSize},
                    legacy_portal::SchoolSigningFields{base + candidate, SchoolSize}) ==
                    legacy_portal::SigningReadiness::Ready) {
                best_score = score;
                best_school = candidate;
            }
        }
        node = read_half(record + 2);
    }
    return best_school;
}

void offer_cpu_scholarships(PPCContext& ctx, uint8_t* base) {
    score_transfer_schools(ctx, base);

    auto native = ctx;
    count_schools(native, base);
    const auto school_count = native.r3.u32;
    if (!school_count || school_count >= 32767) return;
    const auto count = scorebug::read_word(base, Count);
    if (count > legacy_portal::Window::Capacity ||
        !readable_guest_range(base, InterestPool, InterestNodeSize * InterestNodeCount))
        return;
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    constexpr auto SchoolSize = legacy_portal::SchoolSigningFieldsSize;
    constexpr auto PlayerSize = legacy_portal::PlayerProfileSize;
    constexpr auto Stride = legacy_portal::ProspectSize;
    size_t offers = 0;
    std::array<uint32_t, legacy_portal::Window::Capacity> offered_schools{};
    const std::lock_guard lock(portal_window_mutex);
    const auto& candidates = portal_window.records();
    for (uint32_t index = 0; index < count; ++index) {
        const auto row = Queue + index * RowSize;
        const auto player = scorebug::read_word(base, row);
        const auto source = scorebug::read_word(base, row + 4);
        const auto destination = scorebug::read_word(base, row + 8);
        const auto match = std::ranges::find(candidates, player - roster, &legacy_portal::Candidate::player);
        if (match == candidates.end() || !match->prospect || match->source != source - roster ||
            *match->prospect >= table.size() / Stride ||
            !readable_guest_range(base, player, PlayerSize) ||
            !readable_guest_range(base, source, SchoolSize) ||
            !readable_guest_range(base, destination, SchoolSize))
            continue;
        const auto prospect = table.subspan(*match->prospect * Stride).first<Stride>();
        if (!legacy_portal::matches_portal_prospect(prospect,
                std::span<const uint8_t, PlayerSize>{base + player, PlayerSize}) ||
            (prospect[64] & 0x80))
            continue;
        const auto offered = std::span{offered_schools}.first(offers);
        const auto reservations = std::ranges::count(offered, destination);
        if (legacy_portal::check_signing(player,
                legacy_portal::SchoolSigningFields{base + source, SchoolSize},
                legacy_portal::SchoolSigningFields{base + destination, SchoolSize},
                static_cast<unsigned>(reservations)) != legacy_portal::SigningReadiness::Ready)
            continue;
        native = ctx;
        native.r3.u64 = destination;
        user_school_index(native, base);
        if (native.r3.s32 >= 0) continue;

        const auto school_index = (uint32_t{base[destination + 350]} << 8) | base[destination + 351];
        if (school_index >= school_count) continue;
        const auto prospect_address = static_cast<uint32_t>(prospect.data() - base);
        native = ctx;
        native.r3.u64 = prospect_address;
        native.r4.u64 = destination;
        find_recruit_interest(native, base);
        auto node = native.r3.u32;
        if (node >= InterestNodeCount || !base[InterestPool + node * InterestNodeSize + 7]) {
            native = ctx;
            native.r3.u64 = prospect_address;
            native.r4.u64 = school_index;
            native.r5.u64 = 40; // Stock scholarship task's interest points.
            add_recruit_interest(native, base);
            native = ctx;
            native.r3.u64 = prospect_address;
            native.r4.u64 = destination;
            find_recruit_interest(native, base);
            node = native.r3.u32;
            if (node >= InterestNodeCount) continue;
            base[InterestPool + node * InterestNodeSize + 7] = 1;
        }
        offered_schools[offers++] = destination;
    }
    if (offers) REXLOG_INFO("Legacy portal: {} CPU scholarship offers", offers);
}

std::optional<legacy_portal::Window> inspect_portal_candidates(
    const uint8_t* base, const char* stage, bool allow_assignments) {
    // The stock transfer serializer rebases all three pointers against this
    // roster base before storing the queue.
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

void publish_transfer_prospects(uint8_t* base, legacy_portal::Window& window) {
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    constexpr auto Stride = legacy_portal::ProspectSize;
    size_t slot = 0;
    for (const auto& record : window.records()) {
        const auto player = roster + record.player;
        constexpr auto PlayerSize = legacy_portal::PlayerProfileSize;
        if (!readable_guest_range(base, player, PlayerSize)) continue;
        while (slot < table.size() / Stride &&
               legacy_portal::inspect_prospect_slot(table.subspan(slot * Stride).first<Stride>()) !=
                   legacy_portal::ProspectUse::Unclaimed)
            ++slot;
        if (slot == table.size() / Stride) break;

        // Seed only from an inactive record with no commitment or interest list.
        // A prospect registered for this window keeps the existing roster index.
        auto* raw = const_cast<uint8_t*>(table.data() + slot * Stride);
        MEMORY_BASIC_INFORMATION region{};
        if (!VirtualQuery(raw, &region, sizeof(region)) ||
            (region.Protect != PAGE_READWRITE && region.Protect != PAGE_WRITECOPY) ||
            reinterpret_cast<uintptr_t>(raw) + Stride >
                reinterpret_cast<uintptr_t>(region.BaseAddress) + region.RegionSize)
            break;
        auto prospect = std::span<uint8_t, Stride>{raw, Stride};
        const auto player_bytes = std::span<const uint8_t, PlayerSize>{base + player, PlayerSize};
        if (!legacy_portal::publish_prospect(window, record.player, static_cast<uint32_t>(slot),
                                             prospect, player_bytes))
            continue;
        // Stock prospect iterators use bit 0 to expose an open record.
        // Class 3 lets the native commitment logic treat it as recruitable now.
        prospect[65] = (prospect[65] & 0x1f) | (3 << 5);
        prospect[64] &= 0xfe;
        prospect[legacy_portal::ProspectFlagsOffset] = 1 | legacy_portal::PortalProspectFlag;
        ++slot;
    }
}

void inspect_generated_transfers(PPCContext& ctx, uint8_t* base) {
    generate_transfers(ctx, base);
    try {
        auto window = inspect_portal_candidates(base, "generation", false);
        if (experimental_portal && window) publish_transfer_prospects(base, *window);
        {
            const std::lock_guard lock(portal_window_mutex);
            portal_window = window.value_or(legacy_portal::Window{});
            portal_screen_opened = false;
            pending_move_count = 0;
        }
        if (!window || window->records().empty()) return;

        const auto roster = scorebug::read_word(base, RosterBasePointer);
        const auto table = prospect_table(base, roster);
        constexpr auto Stride = legacy_portal::ProspectSize;
        const auto count = table.size() / Stride;

        uint32_t unclaimed = 0;
        for (size_t index = 0; index < count; ++index) {
            const auto row = table.subspan(index * Stride).first<Stride>();
            if (legacy_portal::inspect_prospect_slot(row) == legacy_portal::ProspectUse::Unclaimed)
                ++unclaimed;
        }
        REXLOG_INFO("Legacy portal: {} of {} prospects lack flags or an interest link",
                    unclaimed, count);
    } catch (...) {
        REXLOG_WARN("Legacy portal: could not inspect generated candidates");
    }
}

void reconcile_portal_transfers(PPCContext& ctx, uint8_t* base) {
    const auto count = scorebug::read_word(base, Count);
    if (!count || count > legacy_portal::Window::Capacity) {
        reconcile_transfers(ctx, base);
        return;
    }
    const auto roster = scorebug::read_word(base, RosterBasePointer);
    const auto table = prospect_table(base, roster);
    constexpr auto Stride = legacy_portal::ProspectSize;
    struct Transfer { uint32_t player, source, destination; };
    std::array<Transfer, legacy_portal::Window::Capacity> rows{};
    std::array<uint32_t, legacy_portal::Window::Capacity> retired{};
    size_t written = 0;
    size_t retired_count = 0;
    {
        const std::lock_guard lock(portal_window_mutex);
        const auto original = ctx;
        std::vector<legacy_portal::SigningRequest> existing;
        std::vector<legacy_portal::SigningRequest> requests;
        std::vector<size_t> request_indices;
        constexpr auto SchoolSize = legacy_portal::SchoolSigningFieldsSize;
        const auto keep_stock = [&](const Transfer& transfer) {
            rows[written++] = transfer;
            if (readable_guest_range(base, transfer.source, SchoolSize) &&
                readable_guest_range(base, transfer.destination, SchoolSize))
                existing.push_back({transfer.player,
                    legacy_portal::SchoolSigningFields{base + transfer.source, SchoolSize},
                    legacy_portal::SchoolSigningFields{base + transfer.destination, SchoolSize}, true});
        };
        for (uint32_t index = 0; index < count; ++index) {
            const auto row = Queue + index * RowSize;
            Transfer transfer{scorebug::read_word(base, row), scorebug::read_word(base, row + 4),
                              scorebug::read_word(base, row + 8)};
            const auto& candidates = portal_window.records();
            const auto found = std::ranges::find(candidates, transfer.player - roster,
                                                 &legacy_portal::Candidate::player);
            if (found == candidates.end() || !found->prospect ||
                found->source != transfer.source - roster ||
                *found->prospect >= table.size() / Stride) {
                keep_stock(transfer);
                continue;
            }
            const auto* prospect = table.data() + *found->prospect * Stride;
            constexpr auto PlayerSize = legacy_portal::PlayerProfileSize;
            if (!readable_guest_range(base, transfer.player, PlayerSize) ||
                !legacy_portal::matches_portal_prospect(
                    std::span<const uint8_t, Stride>{prospect, Stride},
                    std::span<const uint8_t, PlayerSize>{base + transfer.player, PlayerSize})) {
                keep_stock(transfer);
                continue;
            }
            const auto prospect_address = static_cast<uint32_t>(prospect - base);
            retired[retired_count++] = prospect_address;
            const auto interest_head = (uint32_t{prospect[74]} << 8) | prospect[75];
            transfer.destination = 0;
            if ((prospect[64] & 0x80) && interest_head < 16000) {
                ctx = original;
                ctx.r3.u64 = prospect_address;
                committed_school(ctx, base);
                transfer.destination = ctx.r3.u32;
            } else {
                transfer.destination = best_portal_offer(original, base, prospect,
                    transfer.player, transfer.source);
            }
            if (!readable_guest_range(base, transfer.source, SchoolSize) ||
                !readable_guest_range(base, transfer.destination, SchoolSize))
                continue;
            request_indices.push_back(written);
            requests.push_back({transfer.player,
                std::span<const uint8_t, SchoolSize>{base + transfer.source, SchoolSize},
                std::span<const uint8_t, SchoolSize>{base + transfer.destination, SchoolSize}});
            rows[written++] = transfer;
        }
        ctx = original;
        const auto stock_count = existing.size();
        existing.insert(existing.end(), requests.begin(), requests.end());
        const auto plan = legacy_portal::plan_signings(existing);
        pending_move_count = 0;
        for (size_t index = 0; index < requests.size(); ++index) {
            auto& row = rows[request_indices[index]];
            if (plan[stock_count + index] != legacy_portal::SigningReadiness::Ready) {
                row = {};
            } else {
                pending_moves[pending_move_count++] = {row.player, row.source, row.destination};
            }
        }
        portal_window = {};
    }
    if (retired_count) {
        for (size_t index = 0; index < retired_count; ++index) {
            retire_portal_prospect(ctx, base, retired[index]);
        }
        uint32_t native_count = 0;
        for (size_t index = 0; index < written; ++index) {
            const auto& row = rows[index];
            if (!row.player) continue;
            const auto address = Queue + native_count++ * RowSize;
            scorebug::write_word(base, address, row.player);
            scorebug::write_word(base, address + 4, row.source);
            scorebug::write_word(base, address + 8, row.destination);
        }
        scorebug::write_word(base, Count, native_count);
    }
    // The stock accounting pass and later membership finalizer now consume
    // the same destinations.
    reconcile_transfers(ctx, base);
}

void verify_portal_membership(PPCContext& ctx, uint8_t* base) {
    finalize_native_transfers(ctx, base);

    const std::lock_guard lock(portal_window_mutex);
    if (!pending_move_count) return;
    size_t moved = 0;
    constexpr auto SchoolSize = legacy_portal::SchoolSigningFieldsSize;
    for (size_t index = 0; index < pending_move_count; ++index) {
        const auto& entry = pending_moves[index];
        if (!readable_guest_range(base, entry.source, SchoolSize) ||
            !readable_guest_range(base, entry.destination, SchoolSize))
            continue;
        const auto result = legacy_portal::check_signing(entry.player,
            legacy_portal::SchoolSigningFields{base + entry.source, SchoolSize},
            legacy_portal::SchoolSigningFields{base + entry.destination, SchoolSize});
        if (result == legacy_portal::SigningReadiness::AlreadyMoved) ++moved;
    }
    if (moved == pending_move_count)
        REXLOG_INFO("Legacy portal: verified {} original players moved schools", moved);
    else
        REXLOG_WARN("Legacy portal: verified {} of {} original players moved schools",
                    moved, pending_move_count);
    pending_move_count = 0;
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
        auto saved = *window;
        {
            const std::lock_guard lock(portal_window_mutex);
            if (matches_native_window(base, portal_window, *window)) saved = portal_window;
        }
        const auto digest = legacy_digest(ctx, base, buffer);
        if (!digest || !legacy_portal::store_snapshot(portal_profile, *digest, saved))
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
    {
        const std::lock_guard lock(portal_window_mutex);
        portal_window = {};
        portal_screen_opened = false;
        pending_move_count = 0;
    }
    try {
        auto snapshot = digest ? legacy_portal::load_snapshot(portal_profile, *digest)
                               : std::nullopt;
        if (!snapshot && !experimental_portal) return;
        auto native = inspect_portal_candidates(base, "restore validation", true);
        if (!native) return;
        if (snapshot && !matches_native_window(base, *snapshot, *native)) {
            REXLOG_WARN("Legacy portal: snapshot does not match restored roster or prospects");
            snapshot.reset();
        }
        if (!snapshot) {
            if (!experimental_portal) return;
            const auto recovered = recover_portal_prospects(base, *native);
            if (!recovered) return;
            REXLOG_INFO("Legacy portal: recovered {} prospect bindings from the save", recovered);
            snapshot = std::move(native);
        }
        const auto count = snapshot->records().size();
        const std::lock_guard lock(portal_window_mutex);
        portal_window = std::move(*snapshot);
        REXLOG_INFO("Legacy portal: restored saved snapshot ({} candidates)", count);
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
    experimental_portal = false;
    portal_class_strings = 0;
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
        } else if (name == "experimental_portal") {
            if (!value.is_boolean())
                throw std::runtime_error("experimental_portal must be a boolean");
            experimental_portal = value.get<bool>();
        } else {
            throw std::runtime_error("Unknown Legacy transfer rule: " + name);
        }
    }
    portal_diagnostics = portal_diagnostics || experimental_portal;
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
             hook(dispatcher, 0x84BCC168, inspect_legacy_load, load_legacy))) &&
           (!experimental_portal ||
            (bind(dispatcher, 0x84BF1E90, committed_school) &&
             bind(dispatcher, 0x84BF07C0, clear_prospect_interest) &&
             bind(dispatcher, 0x84743D98, school_at_index) &&
             bind(dispatcher, 0x84743D00, count_schools) &&
             bind(dispatcher, 0x84BD6F68, user_school_index) &&
             bind(dispatcher, 0x84BF0580, add_recruit_interest) &&
             bind(dispatcher, 0x84BEFB00, find_recruit_interest) &&
             hook(dispatcher, 0x84BE8108, offer_cpu_scholarships, score_transfer_schools) &&
             bind(dispatcher, 0x848635D8, make_portal_string) &&
             hook(dispatcher, 0x84C8AE90, transfer_card_class, recruit_class_text) &&
             hook(dispatcher, 0x84C8B8E8, transfer_list_class, recruit_list_class_text) &&
             hook(dispatcher, 0x84BD5EF0, portal_offer_calendar, recruiting_dates_closed) &&
             hook(dispatcher, 0x84BE7BC8, reconcile_portal_transfers, reconcile_transfers) &&
             hook(dispatcher, 0x84BE7C98, verify_portal_membership, finalize_native_transfers) &&
             hook(dispatcher, 0x84BE1C18, sign_recruits_without_portal_duplicates,
                  sign_native_recruits) &&
             hook(dispatcher, 0x847E3418, show_portal_recruiting, advance_offseason_screen)));
}
