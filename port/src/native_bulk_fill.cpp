#include "native_bulk_fill.h"

#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))

#include <intrin.h>
#include <windows.h>

#include <rex/cvar.h>
#include <rex/logging.h>

REXCVAR_DEFINE_BOOL(ch2k8_native_bulk_fill, true, "CH2K8/Performance",
                   "Fill ordinary guest RAM in bulk");
REXCVAR_DEFINE_BOOL(ch2k8_compare_bulk_fill, false, "CH2K8/Diagnostics",
                   "Alternate between original and native guest RAM fills");

namespace {

bool CompareFill(uint32_t bytes) {
  static const auto start = GetTickCount64();
  const auto phase = (GetTickCount64() - start) / 4000;
  thread_local uint64_t previous_phase = ~uint64_t(0);
  thread_local uint64_t filled_bytes = 0;
  if (phase != previous_phase) {
    REXLOG_INFO("CH2K8 bulk fill phase={} previous_phase={} previous_filled={}",
                phase, previous_phase, filled_bytes);
    previous_phase = phase;
    filled_bytes = 0;
  }
  if (phase % 4 != 1 && phase % 4 != 2) return false;
  filled_bytes += bytes;
  return true;
}

}  // namespace

bool Ch2k8TryBulkFill(uint8_t* base, uint32_t destination, uint32_t pattern, uint32_t bytes) {
  const auto end = uint64_t(destination) + bytes;
  // Limit native writes to a single plain virtual or image mapping.
  const bool ordinary_ram = end <= 0x7F000000 ||
                            (destination >= 0x80000000 && end <= 0xA0000000);
  if (bytes < 128 || ((destination | bytes) & 3u) || destination < 0x10000 ||
      !ordinary_ram || (destination >> 28) != ((end - 1) >> 28))
    return false;
  if (REXCVAR_GET(ch2k8_compare_bulk_fill)) {
    if (!CompareFill(bytes)) return false;
  } else if (!REXCVAR_GET(ch2k8_native_bulk_fill)) {
    return false;
  }

  // The pinned guest loop repeats the same byte in each word. Keep its
  // ascending, aligned 32-bit stores without a guest loop per 16 bytes.
  __stosd(reinterpret_cast<unsigned long*>(base + destination), pattern, bytes / 4);
  return true;
}

#endif
