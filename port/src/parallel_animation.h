#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <rex/ppc.h>

struct Ch2k8AnimationJob {
  PPCContext context;
  uint32_t input_end;
  uint32_t output_begin;
  uint32_t output_end;
  uint32_t staged_begin;
  uint32_t staged_end;
  uint8_t* staged;
  uint64_t writes = 0;
  uint32_t mxcsr = 0;
  bool saw_vector_flush = false;
  bool saw_scalar_flush = false;
  bool invalid_write = false;
  bool deferred = false;
  alignas(16) uint8_t sink[16]{};

  uint8_t* Address(uint8_t* base, uint32_t address) const {
    // Each output byte is read before its own update. The checked source
    // and destination spans cannot alias any other group in this batch.
    return base + address;
  }

  template<class T> T Read(uint8_t* base, uint32_t address) const {
    T value;
    std::memcpy(&value, Address(base, address), sizeof(value));
    if constexpr (sizeof(T) == 2) return __builtin_bswap16(value);
    if constexpr (sizeof(T) == 4) return __builtin_bswap32(value);
  }

  uint8_t* Output(uint32_t address) {
    if (address >= staged_begin && address < staged_end) {
      return staged + (address - staged_begin);
    }
    invalid_write = true;
    return sink;
  }

  template<class T> void Store(uint8_t*, uint32_t address, T value) {
    if constexpr (sizeof(T) == 4) value = __builtin_bswap32(value);
    std::memcpy(Output(address), &value, sizeof(value));
  }

  void SetFlush(bool enabled) {
    const uint32_t previous = context.fpscr.csr;
    if (enabled) {
      context.fpscr.enableFlushMode();
      saw_vector_flush |= context.fpscr.csr != previous;
    } else {
      context.fpscr.disableFlushMode();
      saw_scalar_flush |= context.fpscr.csr != previous;
    }
  }
};

using Ch2k8AnimationBody = void (*)(Ch2k8AnimationJob&, uint8_t*);
using Ch2k8AnimationMerge = void (*)(PPCContext&, const Ch2k8AnimationJob&);

// True means every group completed. On partial writeback, the context
// points to the next group that must execute in the original loop.
bool Ch2k8ParallelAnimationGroups(PPCContext&, uint8_t*, Ch2k8AnimationBody,
                                  Ch2k8AnimationMerge);
