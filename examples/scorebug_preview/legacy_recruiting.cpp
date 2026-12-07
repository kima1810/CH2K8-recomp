#include "scorebug_patch.h"

#include <cmath>
#include <fstream>
#include <nlohmann/json.hpp>
#include <stdexcept>

namespace {
enum class International { Stock, Uncapped, Elite };
International international = International::Stock;
int center_minimum = 0;
bool taller_guards_and_wings = false;
PPCFunc* is_international = nullptr;
PPCFunc* initialize_height = nullptr;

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
        } else {
            throw std::runtime_error("Unknown Legacy recruiting rule: " + name);
        }
    }
    return international != International::Stock || center_minimum || taller_guards_and_wings;
}

bool scorebug::bind_recruiting_rules(rex::runtime::FunctionDispatcher& dispatcher) {
    return (international == International::Stock ||
            hook(dispatcher, 0x84D02E40, international_tier, is_international)) &&
           ((!center_minimum && !taller_guards_and_wings) ||
            hook(dispatcher, 0x84D004E8, recruit_height, initialize_height));
}
