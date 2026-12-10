"""Specialize D3D12 draw classification for direct guest index buffers."""

from prepare_native_assets_sdk import ROOT, once
from prepare_native_draw_sdk import patch_file


def patch_native_primitive_processor(text):
    if '#include <rex/graphics/d3d12/native_indexed_primitives.h>' in text:
        return text
    text = once(text, '#include <algorithm>', '#include <algorithm>\n#include <chrono>')
    text = once(text, '#include <rex/graphics/d3d12/shader.h>',
                '#include <rex/graphics/d3d12/shader.h>\n'
                '#include <rex/graphics/d3d12/native_indexed_primitives.h>')
    return once(text, '''  if (!primitive_processor_->Process(primitive_processing_result)) {
    return false;
  }''', '''  const bool sample_primitive = shared_memory_->ShouldSamplePrimitive();
  const auto primitive_start = sample_primitive ? std::chrono::steady_clock::now()
                                                : std::chrono::steady_clock::time_point{};
  const bool native_primitive = !memexport_used && shared_memory_->NativeIndexedPrimitivesEnabled() &&
      PrepareNativeIndexedPrimitive(regs, primitive_processing_result);
  if (native_primitive) {
    const uint32_t count = primitive_processing_result.host_draw_vertex_count;
    const uint32_t bytes = count << (primitive_processing_result.host_index_format ==
                                    xenos::IndexFormat::kInt16 ? 1 : 2);
    if (!shared_memory_->RequestRange(primitive_processing_result.guest_index_base, bytes,
                                      SharedMemory::UploadSource::kIndex)) {
      REXGPU_ERROR("Primitive processor: Failed to request index buffer 0x{:08X}, 0x{:X} "
                   "bytes needed, in the shared memory",
                   primitive_processing_result.guest_index_base, bytes);
      return false;
    }
  } else if (!primitive_processor_->Process(primitive_processing_result)) {
    return false;
  }
  if (sample_primitive) {
    const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now() - primitive_start).count();
    bool match = true;
    if (!memexport_used && !shared_memory_->NativeIndexedPrimitivesEnabled()) {
      PrimitiveProcessor::ProcessingResult native_result;
      if (PrepareNativeIndexedPrimitive(regs, native_result)) {
        match = native_result == primitive_processing_result;
      }
    }
    shared_memory_->RecordPrimitiveSample(elapsed, native_primitive, match);
  }''')


def prepare_native_primitives(source):
    include = source / 'include/rex/graphics'
    header = include / 'd3d12/native_indexed_primitives.h'
    expected = (ROOT / 'port/sdk_patches/native_indexed_primitives.h').read_bytes()
    if not header.exists() or header.read_bytes() != expected:
        header.write_bytes(expected)
    name = 'src/graphics/d3d12/command_processor.cpp'
    path = source / name
    current = path.read_text(encoding='utf-8')
    updated = patch_native_primitive_processor(current)
    if updated != current:
        path.write_text(updated, encoding='utf-8', newline='\n')
    patch_file(source, 'include/rex/graphics/primitive_processor.h',
               'operator==(const ProcessingResult&)', [
        ('    bool IsTessellated() const {', '''    bool operator==(const ProcessingResult&) const = default;
    bool IsTessellated() const {'''),
    ])
    patch_file(source, 'include/rex/graphics/shared_memory.h',
               'bool NativeIndexedPrimitivesEnabled()', [
        ('  void SetVertexResidencyEnabled(bool enabled)', '''  bool NativeIndexedPrimitivesEnabled() const { return native_indexed_primitives_enabled_; }
  void SetNativeIndexedPrimitivesEnabled(bool enabled) { native_indexed_primitives_enabled_ = enabled; }
  void SetVertexResidencyEnabled(bool enabled)'''),
        ('  bool vertex_residency_enabled_ = false;', '''  bool vertex_residency_enabled_ = false;
  bool native_indexed_primitives_enabled_ = false;'''),
    ])
    patch_file(source, 'src/graphics/shared_memory.cpp',
               'const bool use_direct_indices', [
        ('''    if (use_vertex_residency && merged_ranges.size() == 1) {''', '''    const bool use_direct_indices = native_indexed_primitives_enabled_ &&
                                    source == UploadSource::kIndex;
    if ((use_vertex_residency || use_direct_indices) && merged_ranges.size() == 1) {'''),
        ('''        if (((system_page_flags_valid_[word] | watched_vertex_uploads_[word]) & requested) ==
            requested) {''', '''        const uint64_t valid = system_page_flags_valid_[word] |
                               (use_vertex_residency ? watched_vertex_uploads_[word] : 0);
        if ((valid & requested) == requested) {'''),
    ])
    patch_file(source, 'include/rex/graphics/d3d12/shared_memory.h',
               'bool ShouldSamplePrimitive()', [
        ('  void RefreshPageStateAtFrameEnd(uint64_t frame);', '''  using SharedMemory::NativeIndexedPrimitivesEnabled;
  bool ShouldSamplePrimitive() {
    // Xorshift avoids always picking the same draws in a repeating frame.
    if (!compare_native_primitives_ || !page_refresh_comparison_.measuring) {
      return false;
    }
    primitive_sample_rng_ ^= primitive_sample_rng_ << 13;
    primitive_sample_rng_ ^= primitive_sample_rng_ >> 17;
    primitive_sample_rng_ ^= primitive_sample_rng_ << 5;
    return (primitive_sample_rng_ & 127) == 0;
  }
  void RecordPrimitiveSample(uint64_t ns, bool native, bool match) {
    auto& phase = page_refresh_comparison_;
    phase.primitive_ns += ns;
    ++phase.primitive_samples;
    phase.native_primitive_samples += native;
    phase.primitive_mismatches += !match;
  }
  void RefreshPageStateAtFrameEnd(uint64_t frame);'''),
        ('    uint64_t vertex_copies = 0;', '''    uint64_t vertex_copies = 0;
    uint64_t primitive_ns = 0;
    uint64_t primitive_samples = 0;
    uint64_t native_primitive_samples = 0;
    uint64_t primitive_mismatches = 0;'''),
        ('  } page_refresh_comparison_;', '''  } page_refresh_comparison_;
  bool compare_native_primitives_ = false;
  uint32_t primitive_sample_rng_ = 0xc4a325b7;'''),
    ])
    patch_file(source, 'src/graphics/d3d12/shared_memory.cpp',
               'REXCVAR_DEFINE_BOOL(ch2k8_native_indexed_primitives,', [
        ('REXCVAR_DECLARE(bool, clear_memory_page_state);', '''REXCVAR_DEFINE_BOOL(ch2k8_native_indexed_primitives, false, "GPU/CH2K8",
                    "Use direct D3D12 classification for ordinary guest indexed draws")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_compare_native_indexed_primitives, false, "GPU/CH2K8",
                    "Alternate native indexed primitive processing with the reference path")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, clear_memory_page_state);'''),
        ('  InitializeCommon();', '''  InitializeCommon();
  compare_native_primitives_ = REXCVAR_GET(ch2k8_compare_native_indexed_primitives);
  SetNativeIndexedPrimitivesEnabled(REXCVAR_GET(ch2k8_native_indexed_primitives) &&
                                   !compare_native_primitives_);'''),
        ('''  if (REXCVAR_GET(ch2k8_compare_shared_page_refresh)) {
    constexpr uint64_t kFramesPerPhase''', '''  if (compare_native_primitives_ || REXCVAR_GET(ch2k8_compare_shared_page_refresh)) {
    constexpr uint64_t kFramesPerPhase'''),
        ('''      comparison.measuring = false;''', '''      if (compare_native_primitives_) {
        REXGPU_INFO("CH2K8 primitive phase: phase={} mode={} samples={} native={} mismatches={} ns={}",
                    phase, (phase & 1) == 0 ? "reference" : "native",
                    comparison.primitive_samples, comparison.native_primitive_samples,
                    comparison.primitive_mismatches, comparison.primitive_ns);
      }
      comparison.measuring = false;'''),
        ('''    if (REXCVAR_GET(ch2k8_vertex_residency)) {
      SetVertexResidencyEnabled(!reference);''', '''    if (compare_native_primitives_) {
      SetNativeIndexedPrimitivesEnabled(!reference);
    } else if (REXCVAR_GET(ch2k8_vertex_residency)) {
      SetVertexResidencyEnabled(!reference);'''),
    ])
