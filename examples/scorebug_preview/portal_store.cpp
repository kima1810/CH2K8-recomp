#include "portal_store.h"

#include <Windows.h>
#include <objbase.h>
#include <fstream>

namespace legacy_portal {
namespace {

std::filesystem::path snapshot_path(const std::filesystem::path& profile,
                                   const SaveDigest& digest) {
    constexpr char HexDigits[] = "0123456789abcdef";
    std::string name;
    name.reserve(digest.size() * 2 + 4);
    for (const auto byte : digest) {
        name += HexDigits[byte >> 4];
        name += HexDigits[byte & 15];
    }
    return profile / "legacy-portal" / (name + ".chp");
}

}

bool store_snapshot(const std::filesystem::path& profile, const SaveDigest& digest,
                    const Window& window) {
    const auto path = snapshot_path(profile, digest);
    std::error_code error;
    std::filesystem::create_directories(path.parent_path(), error);
    if (error) return false;

    GUID id{};
    wchar_t suffix[40]{};
    if (CoCreateGuid(&id) != S_OK || !StringFromGUID2(id, suffix, static_cast<int>(std::size(suffix))))
        return false;
    auto temporary = path;
    temporary += suffix;
    const auto bytes = encode_save(window, digest);
    const auto file = CreateFileW(temporary.c_str(), GENERIC_WRITE, 0, nullptr,
                                  CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    const bool valid = WriteFile(file, bytes.data(), static_cast<DWORD>(bytes.size()), &written, nullptr) &&
                       written == bytes.size() && FlushFileBuffers(file);
    CloseHandle(file);
    if (valid && MoveFileExW(temporary.c_str(), path.c_str(),
                             MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
        return true;
    std::filesystem::remove(temporary, error);
    return false;
}

std::optional<Window> load_snapshot(const std::filesystem::path& profile,
                                    const SaveDigest& digest) {
    std::ifstream input(snapshot_path(profile, digest), std::ios::binary | std::ios::ate);
    if (!input) return std::nullopt;
    const auto size = input.tellg();
    if (size < 0 || size > static_cast<std::streamoff>(40 + Window::Capacity * 20))
        return std::nullopt;
    std::vector<uint8_t> bytes(static_cast<size_t>(size));
    input.seekg(0);
    if (!input.read(reinterpret_cast<char*>(bytes.data()), size))
        return std::nullopt;
    return decode_save(bytes, digest);
}

}
