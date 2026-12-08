"""Bypass redundant PM4 draw decoding and D3D12 resource preparation."""

from prepare_native_assets_sdk import once
from prepare_native_draw_sdk import patch_file


def apply_edits(text, edits):
    for old, new in edits:
        text = once(text, old, new)
    return text


def patch_native_pm4(text):
    if 'const bool native_dma_packet' in text:
        return text
    return apply_edits(text, [
        ('''  IndexBufferInfo index_buffer_info;
  switch (vgt_draw_initiator.source_select) {''', '''  IndexBufferInfo index_buffer_info;
  // D3D12 consumes the draw registers directly. A complete, contiguous DMA
  // packet needs neither legacy index metadata nor separate ring reads.
  const bool native_dma_packet = native_command_path_ && count_remaining == 2 &&
      vgt_draw_initiator.source_select == xenos::SourceSelect::kDMA &&
      reader->capacity() - reader->read_offset() >= 2 * sizeof(uint32_t);
  switch (vgt_draw_initiator.source_select) {'''),
        ('''      // Indexed draw.
      is_indexed = true;''', '''      if (native_dma_packet) {
        uint32_t dma[2];
        std::memcpy(dma, reinterpret_cast<const void*>(reader->read_ptr()), sizeof(dma));
        reader->AdvanceRead(sizeof(dma));
        WriteRegister(XE_GPU_REG_VGT_DMA_BASE, rex::byte_swap(dma[0]));
        WriteRegister(XE_GPU_REG_VGT_DMA_SIZE, rex::byte_swap(dma[1]));
        ++native_dma_packets_;
        break;
      }
      // Indexed draw for backends that consume IndexBufferInfo.
      is_indexed = true;'''),
        ('''  reader->AdvanceRead(count_remaining * sizeof(uint32_t));

  if (draw_succeeded)''', '''  if (!native_dma_packet) {
    reader->AdvanceRead(count_remaining * sizeof(uint32_t));
  }

  if (draw_succeeded)'''),
    ])


def patch_native_command_processor(text):
    if 'native_command_path_ = shared_memory_->NativeCommandPath();' in text:
        return text
    return apply_edits(text, [
        ('''  shared_memory_ = std::make_unique<D3D12SharedMemory>(*this, *memory_);
  if (!shared_memory_->Initialize()) {
    REXGPU_ERROR("Failed to initialize shared memory");
    return false;
  }''', '''  shared_memory_ = std::make_unique<D3D12SharedMemory>(*this, *memory_);
  if (!shared_memory_->Initialize()) {
    REXGPU_ERROR("Failed to initialize shared memory");
    return false;
  }
  native_command_path_ = shared_memory_->NativeCommandPath();'''),
        ('''      shared_memory_->RefreshPageStateAtFrameEnd(frame_current_);''', '''      shared_memory_->RefreshPageStateAtFrameEnd(frame_current_);
      native_command_path_ = shared_memory_->NativeCommandPath();'''),
        ('''  const bool native_primitive = !memexport_used && shared_memory_->NativeIndexedPrimitivesEnabled() &&
      PrepareNativeIndexedPrimitive(regs, primitive_processing_result);
  if (native_primitive) {''', '''  const bool native_primitive = !memexport_used &&
      (shared_memory_->NativeIndexedPrimitivesEnabled() || native_command_path_) &&
      PrepareNativeIndexedPrimitive(regs, primitive_processing_result, native_command_path_);
  if (native_primitive && primitive_processing_result.index_buffer_type ==
                             PrimitiveProcessor::ProcessedIndexBufferType::kNone) {
    ++native_auto_draws_;
  }
  if (native_primitive && primitive_processing_result.index_buffer_type ==
                             PrimitiveProcessor::ProcessedIndexBufferType::kGuestDMA) {'''),
        ('''  } else if (!primitive_processor_->Process(primitive_processing_result)) {''',
         '''  } else if (!native_primitive && !primitive_processor_->Process(primitive_processing_result)) {'''),
    ])


def patch_native_command_header(text):
    if 'GetNativeCommandCounts()' in text:
        return text
    text = once(text, '  ID3D12PipelineState* GetD3D12PipelineByHandle(void* handle) const {',
                '''  bool NativeCommandPath() const { return native_command_path_; }
  std::array<uint64_t, 3> GetNativeCommandCounts() const {
    return {native_dma_packets_, native_auto_draws_, native_target_reuses_};
  }
  void RecordNativeTargetReuse() { ++native_target_reuses_; }

  ID3D12PipelineState* GetD3D12PipelineByHandle(void* handle) const {''')
    return once(text, '  uint32_t descriptor_dirty_fetches_ = UINT32_MAX;', '''  uint64_t native_auto_draws_ = 0;
  uint64_t native_target_reuses_ = 0;
  uint32_t descriptor_dirty_fetches_ = UINT32_MAX;''')


def patch_native_targets(text):
    if 'command_processor_.RecordNativeTargetReuse();' in text:
        return text
    text = once(text, '''    } else if (REXCVAR_GET(ch2k8_repeat_render_targets)) {''',
                '''    } else if (command_processor_.NativeCommandPath() || REXCVAR_GET(ch2k8_repeat_render_targets)) {''')
    return once(text, '  // Ensure the render targets are in the needed resource state.',
                '''  if (command_processor_.NativeCommandPath() && are_current_command_list_render_targets_valid_ &&
      !std::memcmp(current_command_list_render_targets_, depth_and_color_render_targets,
                   sizeof(current_command_list_render_targets_))) {
    bool ready = true;
    for (uint32_t slot = 0; slot < 1 + xenos::kMaxColorRenderTargets; ++slot) {
      const auto* target = static_cast<const D3D12RenderTarget*>(depth_and_color_render_targets[slot]);
      if (target && target->resource_state() != (slot == 0 ? D3D12_RESOURCE_STATE_DEPTH_WRITE
                                                          : D3D12_RESOURCE_STATE_RENDER_TARGET)) {
        ready = false;
        break;
      }
    }
    if (ready) {
      command_processor_.RecordNativeTargetReuse();
      return;
    }
  }

  // Ensure the render targets are in the needed resource state.''')


def patch_native_targets_header(text):
    if 'D3D12_RESOURCE_STATES resource_state() const' in text:
        return text
    return once(text, '    D3D12_RESOURCE_STATES SetResourceState(D3D12_RESOURCE_STATES new_state) {',
                '''    D3D12_RESOURCE_STATES resource_state() const { return resource_state_; }
    D3D12_RESOURCE_STATES SetResourceState(D3D12_RESOURCE_STATES new_state) {''')


def prepare_native_command_comparison(source):
    patch_file(source, 'include/rex/graphics/d3d12/shared_memory.h',
               'bool NativeCommandPath() const', [
        ('  bool DrawReuseEnabled() const', '''  bool NativeCommandPath() const { return native_command_path_enabled_; }
  bool DrawReuseEnabled() const'''),
        ('    uint64_t persistent_uploads = 0;', '''    uint64_t persistent_uploads = 0;
    std::array<uint64_t, 3> command_counts_at_start{};'''),
        ('  bool compare_constant_buffers_ = false;', '''  bool compare_constant_buffers_ = false;
  bool native_command_path_enabled_ = false;
  bool compare_native_command_path_ = false;'''),
    ])
    patch_file(source, 'src/graphics/d3d12/shared_memory.cpp',
               'REXCVAR_DEFINE_BOOL(ch2k8_native_command_path,', [
        ('REXCVAR_DECLARE(bool, clear_memory_page_state);', '''REXCVAR_DEFINE_BOOL(ch2k8_native_command_path, false, "GPU/CH2K8",
                    "Bypass ordinary D3D12 draw-packet and resource preparation work")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_compare_native_command_path, false, "GPU/CH2K8",
                    "Alternate D3D12 native commands with the reference path")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, clear_memory_page_state);'''),
        ('  InitializeCommon();', '''  InitializeCommon();
  compare_native_command_path_ = REXCVAR_GET(ch2k8_compare_native_command_path);
  native_command_path_enabled_ = REXCVAR_GET(ch2k8_native_command_path) && !compare_native_command_path_;'''),
        ('''  if (compare_constant_buffers_ || compare_draw_reuse_ || compare_native_primitives_ ||''',
         '''  if (compare_native_command_path_ || compare_constant_buffers_ || compare_draw_reuse_ ||
      compare_native_primitives_ ||'''),
        ('''      comparison.thread_cpu_at_start = PageRefreshThreadCpuTicks();''', '''      if (compare_native_command_path_) {
        comparison.command_counts_at_start = command_processor_.GetNativeCommandCounts();
      }
      comparison.thread_cpu_at_start = PageRefreshThreadCpuTicks();'''),
        ('''      comparison.measuring = false;''', '''      if (compare_native_command_path_) {
        auto counts = command_processor_.GetNativeCommandCounts();
        for (size_t i = 0; i < counts.size(); ++i) {
          counts[i] -= comparison.command_counts_at_start[i];
        }
        REXGPU_INFO("CH2K8 native command phase: phase={} dma={} auto={} targets={}",
                    phase, counts[0], counts[1], counts[2]);
      }
      comparison.measuring = false;'''),
        ('''    if (compare_constant_buffers_) {
      constant_buffers_enabled_ = !reference;''', '''    if (compare_native_command_path_) {
      native_command_path_enabled_ = !reference;
    } else if (compare_constant_buffers_) {
      constant_buffers_enabled_ = !reference;'''),
    ])


def prepare_native_command_path(source):
    for name, patch in [
        ('src/graphics/command_processor.cpp', patch_native_pm4),
        ('src/graphics/d3d12/command_processor.cpp', patch_native_command_processor),
        ('include/rex/graphics/d3d12/command_processor.h', patch_native_command_header),
        ('src/graphics/d3d12/render_target_cache.cpp', patch_native_targets),
        ('include/rex/graphics/d3d12/render_target_cache.h', patch_native_targets_header),
    ]:
        path = source / name
        text = path.read_text(encoding='utf-8')
        updated = patch(text)
        if updated != text:
            path.write_text(updated, encoding='utf-8', newline='\n')
    patch_file(source, 'include/rex/graphics/command_processor.h',
               'bool native_command_path_ = false;', [
        ('  virtual bool IssueDraw(xenos::PrimitiveType prim_type, uint32_t index_count,',
         '''  bool native_command_path_ = false;
  uint64_t native_dma_packets_ = 0;
  virtual bool IssueDraw(xenos::PrimitiveType prim_type, uint32_t index_count,'''),
    ])
    prepare_native_command_comparison(source)
