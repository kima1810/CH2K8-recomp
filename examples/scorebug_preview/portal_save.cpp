#include "portal_save.h"

namespace legacy_portal {
namespace {

constexpr std::array<uint8_t, 4> Format = {'C', 'H', 'P', 1};
constexpr size_t RecordSize = 20;
constexpr uint32_t HasProspect = 1;
constexpr uint32_t HasDestination = 2;
constexpr uint32_t Signed = 4;

void append_word(std::vector<uint8_t>& bytes, uint32_t word) {
    for (int shift = 24; shift >= 0; shift -= 8)
        bytes.push_back(static_cast<uint8_t>(word >> shift));
}

uint32_t read_word(std::span<const uint8_t, 4> bytes) {
    uint32_t word = 0;
    for (const auto byte : bytes)
        word = (word << 8) | byte;
    return word;
}

}

std::vector<uint8_t> encode_save(const Window& window, const SaveDigest& digest) {
    std::vector<uint8_t> bytes;
    const auto& records = window.records();
    bytes.reserve(Format.size() + digest.size() + 4 + records.size() * RecordSize);
    bytes.insert(bytes.end(), Format.begin(), Format.end());
    bytes.insert(bytes.end(), digest.begin(), digest.end());
    append_word(bytes, static_cast<uint32_t>(records.size()));
    for (const auto& record : records) {
        append_word(bytes, record.player);
        append_word(bytes, record.source);
        append_word(bytes, record.prospect.value_or(0));
        append_word(bytes, record.destination.value_or(0));
        uint32_t flags = 0;
        if (record.prospect) flags |= HasProspect;
        if (record.destination) flags |= HasDestination;
        if (record.signed_player) flags |= Signed;
        append_word(bytes, flags);
    }
    return bytes;
}

std::optional<Window> decode_save(std::span<const uint8_t> bytes, const SaveDigest& digest) {
    const auto count_offset = Format.size() + digest.size();
    const auto header_size = count_offset + 4;
    if (bytes.size() < header_size ||
        !std::ranges::equal(bytes.first(Format.size()), Format) ||
        !std::ranges::equal(bytes.subspan(Format.size(), digest.size()), digest))
        return std::nullopt;

    const auto count = read_word(bytes.subspan(count_offset).first<4>());
    if (count > Window::Capacity || bytes.size() != header_size + count * RecordSize)
        return std::nullopt;

    std::vector<Candidate> records;
    records.reserve(count);
    bytes = bytes.subspan(header_size);
    for (uint32_t index = 0; index < count; ++index) {
        const auto prospect = read_word(bytes.subspan<8, 4>());
        const auto destination = read_word(bytes.subspan<12, 4>());
        const auto flags = read_word(bytes.subspan<16, 4>());
        if ((flags & ~(HasProspect | HasDestination | Signed)) ||
            (!(flags & HasProspect) && prospect) ||
            (!(flags & HasDestination) && destination))
            return std::nullopt;
        Candidate record{read_word(bytes.first<4>()), read_word(bytes.subspan<4, 4>())};
        if (flags & HasProspect) record.prospect = prospect;
        if (flags & HasDestination) record.destination = destination;
        record.signed_player = (flags & Signed) != 0;
        records.push_back(record);
        bytes = bytes.subspan(RecordSize);
    }
    return Window::restore(records);
}

}
