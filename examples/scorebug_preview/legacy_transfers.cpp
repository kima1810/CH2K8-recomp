#include "scorebug_patch.h"

#include <fstream>
#include <nlohmann/json.hpp>
#include <stdexcept>

namespace {
enum class Frequency { Stock, More, MuchMore, Maximum, MaximumLoose, Extreme };

Frequency frequency = Frequency::Stock;
float unhappiness_threshold = 0;
bool immediate_eligibility = false;
PPCFunc* transfer_rng = nullptr;
PPCFunc* evaluate_player = nullptr;
PPCFunc* add_to_school = nullptr;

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
        } else {
            throw std::runtime_error("Unknown Legacy transfer rule: " + name);
        }
    }
    return frequency != Frequency::Stock || unhappiness_threshold > 0 || immediate_eligibility;
}

bool scorebug::bind_transfer_rules(rex::runtime::FunctionDispatcher& dispatcher) {
    return (frequency == Frequency::Stock ||
            hook(dispatcher, 0x84D54950, transfer_chance, transfer_rng)) &&
           ((value_threshold() == 0 && unhappiness_threshold == 0) ||
            hook(dispatcher, 0x84CF4750, transfer_evaluation, evaluate_player)) &&
           (!immediate_eligibility ||
            hook(dispatcher, 0x84D0BFD0, transfer_eligibility, add_to_school));
}
