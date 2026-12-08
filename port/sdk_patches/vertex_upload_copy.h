#pragma once

#include <cstddef>
#include <cstdint>

#if defined(_M_X64) || defined(__x86_64__)
#include <emmintrin.h>
#endif

namespace rex::graphics::ch2k8 {
#if defined(_M_X64) || defined(__x86_64__)
inline thread_local bool vertex_upload_stores_pending = false;

inline bool CanStreamVertexUpload(const void* destination, size_t bytes) {
  return bytes >= 4096 && !(bytes & 127) && !(reinterpret_cast<uintptr_t>(destination) & 63);
}

inline void StreamVertexUpload(void* destination, const void* source, size_t bytes) {
  auto* output = static_cast<__m128i*>(destination);
  auto* input = static_cast<const __m128i*>(source);
  for (size_t i = 0; i < bytes / 16; i += 8) {
    for (size_t lane = 0; lane < 8; ++lane) {
      _mm_stream_si128(output + i + lane, _mm_loadu_si128(input + i + lane));
    }
  }
  vertex_upload_stores_pending = true;
}

inline void FlushVertexUploadStores() {
  if (vertex_upload_stores_pending) {
    // Order the write-combined stores before the graphics thread submits GPU reads.
    _mm_sfence();
    vertex_upload_stores_pending = false;
  }
}
#else
inline bool CanStreamVertexUpload(const void*, size_t) { return false; }
inline void StreamVertexUpload(void*, const void*, size_t) {}
inline void FlushVertexUploadStores() {}
#endif
}  // namespace rex::graphics::ch2k8
