#include "scorebug_patch.h"

#include <algorithm>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <nlohmann/json.hpp>
#include <stdexcept>

namespace {
constexpr uint32_t MatchMode = 0x8565cc80;
constexpr uint32_t LiveClock = 0x859fd7a8;
constexpr uint32_t FullReset = 0x859fd9e0;
constexpr uint32_t FirstResetFloor = 0x859fd9e4;
constexpr uint32_t SecondResetFloor = 0x859fd9e8;
constexpr uint32_t RetailDuration = std::bit_cast<uint32_t>(35.f);
constexpr uint32_t CourtWidth = 0x85a8ad40;
constexpr uint32_t CornerBoundary = 0x85a8ad48;
constexpr uint32_t ArcRadius = 0x85a8ad50;
constexpr float CentimetersPerInch = 2.54f;
constexpr float SidelineClearance = 24.f * CentimetersPerInch;
PPCFunc* initialize_timers = nullptr;
PPCFunc* initialize_court = nullptr;
PPCFunc* initialize_dribble_tier = nullptr;
uint32_t configured_duration = 0;
float configured_arc = 0;
bool configured_big_dribbling = false;

void apply_dribble_rules(PPCContext& ctx, uint8_t* base) {
    const auto player = ctx.r3.u32;
    const auto animation = ctx.r4.u32;
    initialize_dribble_tier(ctx, base);

    constexpr uint32_t TierOffset = 588;
    constexpr uint32_t RatingDataOffset = 316;
    constexpr uint32_t RatingOffset = 62;
    constexpr uint16_t TopTierRating = 80 * 100;
    if (scorebug::read_word(base, animation + TierOffset) != 2) return;
    const auto ratings = scorebug::read_word(base, player + RatingDataOffset);
    if (!ratings) return;
    uint16_t rating;
    std::memcpy(&rating, base + ratings + RatingOffset, sizeof(rating));
    scorebug::write_word(base, animation + TierOffset,
                       std::byteswap(rating) >= TopTierRating ? 0 : 1);
}

void apply_match_rules(PPCContext& ctx, uint8_t* base) {
    initialize_timers(ctx, base);
    const auto mode = scorebug::read_word(base, MatchMode);
    if (mode == 7 || mode == 8 ||
        scorebug::read_word(base, LiveClock) != RetailDuration ||
        scorebug::read_word(base, FullReset) != RetailDuration ||
        scorebug::read_word(base, FirstResetFloor) != RetailDuration ||
        scorebug::read_word(base, SecondResetFloor) != RetailDuration) return;

    // Change the initialized timer and the source values used by stock resets.
    // The original countdown, violation handling, and HUD keep reading the
    // native clock. The guest's shot-clock enable setting still applies.
    for (const auto field : {LiveClock, FullReset, FirstResetFloor, SecondResetFloor})
        scorebug::write_word(base, field, configured_duration);
}

void apply_court_rules(PPCContext& ctx, uint8_t* base) {
    initialize_court(ctx, base);
    const auto mode = scorebug::read_word(base, MatchMode);
    if (mode == 7 || mode == 8) return;
    const auto width = std::bit_cast<float>(scorebug::read_word(base, CourtWidth));
    if (!std::isfinite(width) || width * .5f <= SidelineClearance) return;
    const auto arc = std::min(configured_arc, width * .5f - SidelineClearance);
    // The native corner branch starts at the baseline-side edge of the
    // semicircle. Equal offsets keep the two parts of the boundary joined.
    const auto value = std::bit_cast<uint32_t>(arc);
    scorebug::write_word(base, ArcRadius, value);
    scorebug::write_word(base, CornerBoundary, value);
}
}

bool scorebug::load_match_rules(const std::filesystem::path& profile) {
    configured_duration = 0;
    configured_arc = 0;
    configured_big_dribbling = false;
    const auto path = profile / "chmod-match-rules.json";
    if (!std::filesystem::exists(path)) return false;
    if (!std::filesystem::is_regular_file(path) || std::filesystem::file_size(path) > 1024)
        throw std::runtime_error("Invalid match rules file");
    nlohmann::json config;
    std::ifstream(path) >> config;
    if (!config.is_object() || !config.contains("version") ||
        !config["version"].is_number_integer() || config["version"] != 1)
        throw std::runtime_error("Expected match rules version 1");
    for (const auto& [name, value] : config.items()) {
        if (name == "version") continue;
        if (name == "shot_clock_seconds") {
            if (!value.is_number_integer() || value < 1 || value > 99)
                throw std::runtime_error("shot_clock_seconds must be an integer from 1 to 99");
            configured_duration = std::bit_cast<uint32_t>(value.get<float>());
        } else if (name == "three_point_distance_inches") {
            if (!value.is_number() || value < 1 || value > 300)
                throw std::runtime_error("three_point_distance_inches must be from 1 to 300");
            configured_arc = value.get<float>() * CentimetersPerInch;
        } else if (name == "bigs_use_ballhandling") {
            if (!value.is_boolean())
                throw std::runtime_error("bigs_use_ballhandling must be a boolean");
            configured_big_dribbling = value.get<bool>();
        } else {
            throw std::runtime_error("Unknown match rule: " + name);
        }
    }
    return configured_duration || configured_arc || configured_big_dribbling;
}

bool scorebug::bind_match_rules(rex::runtime::FunctionDispatcher& dispatcher) {
    return (!configured_duration || hook(dispatcher, 0x84A06F98, apply_match_rules, initialize_timers)) &&
           (!configured_arc || hook(dispatcher, 0x84B84208, apply_court_rules, initialize_court)) &&
           (!configured_big_dribbling ||
            hook(dispatcher, 0x848AAC20, apply_dribble_rules, initialize_dribble_tier));
}
