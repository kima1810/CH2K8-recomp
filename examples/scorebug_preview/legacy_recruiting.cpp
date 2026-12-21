#include "scorebug_patch.h"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <nlohmann/json.hpp>
#include <stdexcept>

namespace {
enum class International { Stock, Uncapped, Elite };
International international = International::Stock;
int center_minimum = 0;
bool taller_guards_and_wings = false;
bool skilled_bigs = false;
bool protect_player_slots = false;
bool freshmen_declare_early = false;
PPCFunc* is_international = nullptr;
PPCFunc* initialize_height = nullptr;
PPCFunc* roll_rating = nullptr;
PPCFunc* take_player_slot = nullptr;
PPCFunc* recruiting_school_count = nullptr;
PPCFunc* recruiting_school_at = nullptr;
PPCFunc* draft_evaluation = nullptr;

void international_tier(PPCContext& ctx, uint8_t* base) {
    const auto caller = ctx.lr;
    is_international(ctx, base);
    if (caller != 0x84D01D50 || !ctx.r3.u32) return;
    if (international == International::Elite && ctx.r26.u32 < 3)
        ctx.r26.u64 = 3;
    ctx.r3.u64 = 0;
}

float read_float(const uint8_t* base, uint32_t address) {
    return std::bit_cast<float>(scorebug::read_word(base, address));
}

void skilled_big_rating(PPCContext& ctx, uint8_t* base) {
    const auto caller = ctx.lr;
    const auto position = ctx.r3.u32;
    const auto attribute = ctx.r5.u32;
    roll_rating(ctx, base);
    if (caller != 0x84D01EDC || (position != 3 && position != 4)) return;

    struct Range { uint32_t attribute; int pf_min, pf_max, c_min, c_max; };
    constexpr Range Ranges[] = {
        {1, 55, 85, 50, 82}, {2, 45, 85, 40, 80}, {3, 55, 88, 55, 85},
        {6, 55, 80, 50, 75}, {23, 55, 80, 50, 78},
    };
    const auto range = std::ranges::find(Ranges, attribute, &Range::attribute);
    if (range == std::end(Ranges)) return;

    constexpr uint32_t StockMinimum = 0x855F48A8;
    constexpr uint32_t StockStep = 0x85D62EB0;
    const auto offset = (position * 30 + attribute) * 4;
    const auto stock_min = scorebug::read_word(base, StockMinimum + offset);
    const auto span = 11.0f * read_float(base, StockStep + offset);
    if (stock_min > 99 || !std::isfinite(span) || span <= 0) return;
    const auto minimum = position == 3 ? range->pf_min : range->c_min;
    const auto maximum = position == 3 ? range->pf_max : range->c_max;
    const auto fraction = std::clamp((static_cast<float>(ctx.r3.s32) - stock_min) / span,
                                     0.0f, 1.0f);
    ctx.r3.u64 = static_cast<uint32_t>(std::lround(minimum + fraction * (maximum - minimum)));
}

bool belongs_to_school(const PPCContext& caller, uint8_t* base, uint32_t player) {
    auto native = caller;
    recruiting_school_count(native, base);
    const auto count = native.r3.u32;
    if (count >= 32767) return true;
    for (uint32_t index = 0; index < count; ++index) {
        native = caller;
        native.r3.u64 = index;
        recruiting_school_at(native, base);
        const auto school = native.r3.u32;
        if (!school) continue;
        const auto members = (uint32_t{base[school + 344]} << 8) | base[school + 345];
        if (members > 18) return true;
        for (uint32_t member = 0; member < members; ++member) {
            if (scorebug::read_word(base, school + 60 + member * 4) == player)
                return true;
        }
    }
    return false;
}

void allocate_unoccupied_player(PPCContext& ctx, uint8_t* base) {
    const auto caller = ctx;
    // The stock allocator removes each returned pointer from the free pool.
    // Discard stale free entries which still belong to a school's roster.
    for (unsigned attempt = 0; attempt < 2500; ++attempt) {
        ctx = caller;
        take_player_slot(ctx, base);
        if (!ctx.r3.u32 || !belongs_to_school(caller, base, ctx.r3.u32)) return;
    }
    ctx.r3.u64 = 0;
}

void freshmen_draft_threshold(PPCContext& ctx, uint8_t* base) {
    const auto caller = ctx.lr;
    draft_evaluation(ctx, base);
    // Here r29 is the temporary rank-table class selector. The player
    // record is untouched, including the class used by departure reports.
    if (caller == 0x84BE3090 && ctx.r29.u32 == 4)
        ctx.r29.u64 = 6;
}

void recruit_height(PPCContext& ctx, uint8_t* base) {
    if (ctx.lr == 0x84D01E98) {
        const auto position = ctx.r29.u32;
        const auto player_class = ctx.r28.u32;
        constexpr int GuardWingMinimum[] = {70, 73, 76};
        constexpr int GuardWingMaximum[] = {78, 80, 82};
        int minimum = 0;
        int maximum = 0;
        if (position < 3 && taller_guards_and_wings) {
            minimum = GuardWingMinimum[position];
            maximum = GuardWingMaximum[position];
        } else if (position == 4 && center_minimum) {
            minimum = center_minimum;
            maximum = center_minimum + 7;
        }
        if (minimum && player_class < 9) {
            const auto stock_minimum = read_float(base, ctx.r27.u32 + 468 + position * 4);
            const auto stock_maximum = read_float(base, ctx.r27.u32 + 812 + position * 4);
            const auto adjustment = read_float(base, 0x8217B054 + player_class * 4);
            const auto span = stock_maximum - stock_minimum;
            // Recover the existing roll from the unrounded value in f13.
            if (span > 0) {
                const auto roll = (ctx.f13.f64 - adjustment - stock_minimum) * 11 / span;
                const auto bucket = std::round(roll);
                if (bucket >= 0 && bucket <= 11 && std::abs(roll - bucket) < 0.001) {
                    const auto height = std::round(minimum + (maximum - minimum) * bucket / 11 + adjustment);
                    if (height > 0 && height <= 127) {
                        const auto field = ctx.r3.u32 + 64;
                        const auto packed = scorebug::read_word(base, field);
                        scorebug::write_word(base, field,
                                            (packed & ~0x7Fu) | static_cast<uint32_t>(height));
                        ctx.r4.u64 = static_cast<uint32_t>(height);
                    }
                }
            }
        }
    }
    initialize_height(ctx, base);
}
}

bool scorebug::load_recruiting_rules(const std::filesystem::path& profile) {
    international = International::Stock;
    center_minimum = 0;
    taller_guards_and_wings = false;
    skilled_bigs = false;
    protect_player_slots = false;
    freshmen_declare_early = false;
    const auto path = profile / "chmod-legacy-recruiting.json";
    if (!std::filesystem::exists(path)) return false;
    if (!std::filesystem::is_regular_file(path) || std::filesystem::file_size(path) > 1024)
        throw std::runtime_error("Invalid Legacy recruiting rules file");
    nlohmann::json config;
    std::ifstream(path) >> config;
    if (!config.is_object() || !config.contains("version") ||
        !config["version"].is_number_integer() || config["version"] != 1)
        throw std::runtime_error("Expected Legacy recruiting rules version 1");
    for (const auto& [name, value] : config.items()) {
        if (name == "version") continue;
        if (name == "international_tier") {
            if (value == "stock") international = International::Stock;
            else if (value == "uncapped") international = International::Uncapped;
            else if (value == "elite") international = International::Elite;
            else throw std::runtime_error("Unknown international talent tier");
        } else if (name == "center_height") {
            if (value == "stock") center_minimum = 0;
            else if (value == "taller") center_minimum = 81;
            else if (value == "much_taller") center_minimum = 83;
            else throw std::runtime_error("Unknown center height preset");
        } else if (name == "taller_guards_and_wings") {
            if (!value.is_boolean())
                throw std::runtime_error("taller_guards_and_wings must be a boolean");
            taller_guards_and_wings = value.get<bool>();
        } else if (name == "skilled_bigs" || name == "protect_player_slots" ||
                   name == "freshmen_declare_early") {
            if (!value.is_boolean())
                throw std::runtime_error(name + " must be a boolean");
            if (name == "skilled_bigs") skilled_bigs = value.get<bool>();
            else if (name == "protect_player_slots") protect_player_slots = value.get<bool>();
            else freshmen_declare_early = value.get<bool>();
        } else {
            throw std::runtime_error("Unknown Legacy recruiting rule: " + name);
        }
    }
    return international != International::Stock || center_minimum || taller_guards_and_wings ||
           skilled_bigs || protect_player_slots || freshmen_declare_early;
}

bool scorebug::bind_recruiting_rules(rex::runtime::FunctionDispatcher& dispatcher) {
    return (international == International::Stock ||
            hook(dispatcher, 0x84D02E40, international_tier, is_international)) &&
           ((!center_minimum && !taller_guards_and_wings) ||
            hook(dispatcher, 0x84D004E8, recruit_height, initialize_height)) &&
           (!skilled_bigs || hook(dispatcher, 0x84CFC970, skilled_big_rating, roll_rating)) &&
           (!freshmen_declare_early ||
            hook(dispatcher, 0x84CF4758, freshmen_draft_threshold, draft_evaluation)) &&
           (!protect_player_slots ||
            (bind(dispatcher, 0x84743D00, recruiting_school_count) &&
             bind(dispatcher, 0x84743D98, recruiting_school_at) &&
             hook(dispatcher, 0x84CF6950, allocate_unoccupied_player, take_player_slot)));
}
