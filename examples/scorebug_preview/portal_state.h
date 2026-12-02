#pragma once

#include <algorithm>
#include <cstdint>
#include <optional>
#include <vector>

namespace legacy_portal {

// IDs are serialized roster identities supplied by the Xbox adapter.
// Zero is a valid roster index. Live guest pointers never enter this state.
struct Candidate {
    uint32_t player;
    uint32_t source;
    std::optional<uint32_t> prospect;
    std::optional<uint32_t> destination;
    bool signed_player = false;
};

class Window {
public:
    static constexpr size_t Capacity = 400;

    bool admit(uint32_t player, uint32_t source) {
        if (candidates_.size() >= Capacity || find_player(player)) return false;
        candidates_.push_back({player, source, {}, {}, false});
        return true;
    }

    bool bind(uint32_t player, uint32_t prospect) {
        auto* candidate = find_player(player);
        if (!candidate || candidate->prospect) return false;
        if (find_prospect(prospect)) return false;
        candidate->prospect = prospect;
        return true;
    }

    bool commit(uint32_t prospect, uint32_t school) {
        auto* candidate = find_prospect(prospect);
        if (!candidate || candidate->signed_player || candidate->source == school)
            return false;
        candidate->destination = school;
        return true;
    }

    bool cancel(uint32_t prospect) {
        auto* candidate = find_prospect(prospect);
        if (!candidate || candidate->signed_player) return false;
        candidate->destination.reset();
        return true;
    }

    // Call only after the adapter verifies the destination contains the
    // original player and the source no longer does.
    bool confirm_signing(uint32_t prospect, uint32_t school) {
        auto* candidate = find_prospect(prospect);
        if (!candidate || candidate->destination != school || candidate->signed_player)
            return false;
        candidate->signed_player = true;
        return true;
    }

    const Candidate* lookup(uint32_t prospect) const {
        const auto it = std::ranges::find(candidates_, std::optional{prospect}, &Candidate::prospect);
        return it == candidates_.end() ? nullptr : &*it;
    }

    const std::vector<Candidate>& records() const { return candidates_; }

    // Replay validation into a fresh window, so a bad save cannot partially
    // replace the current set of candidates.
    static std::optional<Window> restore(const std::vector<Candidate>& records) {
        Window window;
        for (const auto& record : records) {
            if (!window.admit(record.player, record.source)) return std::nullopt;
            if (record.prospect && !window.bind(record.player, *record.prospect))
                return std::nullopt;
            if (record.destination &&
                (!record.prospect || !window.commit(*record.prospect, *record.destination)))
                return std::nullopt;
            if (record.signed_player &&
                (!record.destination || !window.confirm_signing(*record.prospect, *record.destination)))
                return std::nullopt;
        }
        return window;
    }

private:
    Candidate* find_player(uint32_t player) {
        const auto it = std::ranges::find(candidates_, player, &Candidate::player);
        return it == candidates_.end() ? nullptr : &*it;
    }

    Candidate* find_prospect(uint32_t prospect) {
        const auto it = std::ranges::find(candidates_, std::optional{prospect}, &Candidate::prospect);
        return it == candidates_.end() ? nullptr : &*it;
    }

    std::vector<Candidate> candidates_;
};

}
