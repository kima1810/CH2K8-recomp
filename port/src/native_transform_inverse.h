#pragma once

#include <array>
#include <bit>
#include <cmath>

inline bool Ch2k8InvertRigidTransform(PPCContext& ctx, uint8_t* base) {
#if defined(_M_X64) || defined(__x86_64__)
  const uint32_t output = ctx.r3.u32;
  const uint32_t input = ctx.r4.u32;
  constexpr uint32_t kBytes = 64;
  const auto ram = [](uint32_t address) {
    return address >= 0x10000 && (address <= 0x7F000000 - kBytes ||
        (address >= 0xA0000000 && address <= 0xC0000000 - kBytes));
  };
  if ((output | input) & 3u || !ram(input) || !ram(output) ||
      (input < output + kBytes && output < input + kBytes) ||
      (simde_mm_getcsr() & 0x1F80) != 0x1F80)
    return false;

  std::array<uint32_t, 16> words;
  for (unsigned i = 0; i < words.size(); ++i) {
    const auto value = REX_LOAD_U32(input + 4 * i);
    const auto exponent = value & 0x7F800000u;
    if (exponent == 0x7F800000u || (!exponent && (value & 0x007FFFFFu))) return false;
    words[i] = value;
  }

  ctx.cr6.compare<uint32_t>(input, output, ctx.xer);
  ctx.fpscr.disableFlushMode();
  // The guest transposes the three basis rows and negates the transformed
  // translation. These lanes are finite normal numbers or signed zeros, so
  // the original float-to-double-to-float copies preserve their bits.
  for (unsigned i = 3; i < words.size(); i += 4)
    REX_STORE_U32(output + 4 * i, words[i]);
  for (unsigned axis = 0; axis < 3; ++axis) {
    for (unsigned column = 0; column < 3; ++column)
      REX_STORE_U32(output + 16 * axis + 4 * column, words[4 * column + axis]);
  }

  const auto f = [&words](unsigned slot) { return double(std::bit_cast<float>(words[slot])); };
  const auto rounded = [](double v) { return double(float(v)); };
  const auto store = [&](unsigned offset, double v) {
    REX_STORE_U32(output + offset, std::bit_cast<uint32_t>(float(v)));
  };
  const auto x = f(12), y = f(13), z = f(14);
  const auto a = rounded(std::fma(x, f(0), rounded(f(1) * y)));
  store(48, rounded(-std::fma(f(2), z, a)));
  const auto b = rounded(std::fma(y, f(5), rounded(x * f(4))));
  store(52, rounded(-std::fma(f(6), z, b)));
  ctx.f0.f64 = rounded(-std::fma(z, f(10), rounded(std::fma(y, f(9), rounded(x * f(8))))));
  store(56, ctx.f0.f64);
  ctx.f10.f64 = f(10);
  ctx.f11.f64 = z;
  ctx.f12.f64 = f(9);
  ctx.f13.f64 = y;
  return true;
#else
  return false;
#endif
}
