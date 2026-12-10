"""Keep watched D3D12 vertex uploads resident across frame refreshes."""

from prepare_native_assets_sdk import once
from prepare_native_draw_sdk import patch_file


def patch_vertex_residency_header(declaration):
    if 'bool RequestMissingVertexBuffers(' in declaration:
        return declaration
    return once(declaration, '  void InvalidateAllVertexBufferResidency();',
                '''  bool RequestMissingVertexBuffers(const RegisterFile& regs, uint32_t missing_low,
                                   uint32_t missing_middle, uint32_t missing_high);
  void InvalidateAllVertexBufferResidency();''')


def patch_vertex_residency_processor(text):
    if 'bool D3D12CommandProcessor::RequestMissingVertexBuffers(' in text:
        return text
    begin = text.index('  // Ensure vertex buffers are resident.\n')
    end = text.index('  // Gather memexport ranges', begin)
    helper = '''bool D3D12CommandProcessor::RequestMissingVertexBuffers(
    const RegisterFile& regs, uint32_t missing_low, uint32_t missing_middle,
    uint32_t missing_high) {
''' + text[begin:end].removeprefix('  // Ensure vertex buffers are resident.\n') + '''  return true;
}

'''
    loop_begin = helper.index('  const Shader::ConstantRegisterMap& constant_map_vertex')
    loop_end = helper.index('    uint32_t j;\n', loop_begin)
    helper = helper[:loop_begin] + '''  const uint32_t missing[] = {missing_low, missing_middle, missing_high};
  for (uint32_t i = 0; i < rex::countof(missing); ++i) {
    uint32_t vfetch_bits_remaining = missing[i];
''' + helper[loop_end:]
    text = text[:begin] + '''  // Keep range scratch space and fetch decoding off the all-resident draw path.
  const auto& fetches = vertex_shader->constant_register_map().vertex_fetch_bitmap;
  static_assert(rex::countof(fetches) == 3);
  const uint64_t resident_low = vertex_buffers_in_sync_[0];
  const uint32_t missing_low = fetches[0] & ~uint32_t(resident_low);
  const uint32_t missing_middle = fetches[1] & ~uint32_t(resident_low >> 32);
  const uint32_t missing_high = fetches[2] & ~uint32_t(vertex_buffers_in_sync_[1]);
  if ((missing_low | missing_middle | missing_high) &&
      !RequestMissingVertexBuffers(regs, missing_low, missing_middle, missing_high)) {
    return false;
  }

''' + text[end:]
    anchor = 'bool D3D12CommandProcessor::IssueDraw_MemexportReadbackFullPath'
    return once(text, anchor, helper + anchor)


def prepare_vertex_residency(source):
    for name, patch in [
        ('include/rex/graphics/d3d12/command_processor.h', patch_vertex_residency_header),
        ('src/graphics/d3d12/command_processor.cpp', patch_vertex_residency_processor),
    ]:
        path = source / name
        text = path.read_text(encoding='utf-8')
        updated = patch(text)
        if updated != text:
            path.write_text(updated, encoding='utf-8', newline='\n')
    patch_file(source, 'include/rex/graphics/shared_memory.h',
               'void InitializeVertexResidency()', [
        ('  void InitializeCommon();', '''  void InitializeCommon();
  // D3D12 only. Leave the general page validity policy intact for other users.
  void InitializeVertexResidency();
  void SetVertexResidencyEnabled(bool enabled) { vertex_residency_enabled_ = enabled; }'''),
        ('  uint32_t num_system_page_flags_ = 0;', '''  uint32_t num_system_page_flags_ = 0;
  bool vertex_residency_enabled_ = false;
  std::vector<uint64_t> watched_vertex_uploads_;'''),
    ])
    patch_file(source, 'src/graphics/shared_memory.cpp',
               'void SharedMemory::InitializeVertexResidency()', [
        ('void SharedMemory::InitializeSparseHostGpuMemory(', '''void SharedMemory::InitializeVertexResidency() {
  auto global_lock = global_critical_region_.Acquire();
  if (memory_invalidation_callback_handle_) {
    watched_vertex_uploads_.assign(num_system_page_flags_, 0);
  }
}

void SharedMemory::InitializeSparseHostGpuMemory('''),
        ('  system_page_flags_valid_.clear();', '''  watched_vertex_uploads_.clear();
  vertex_residency_enabled_ = false;
  system_page_flags_valid_.clear();'''),
        ('''void SharedMemory::InvalidateAllPages() {
  auto global_lock = global_critical_region_.Acquire();''', '''void SharedMemory::InvalidateAllPages() {
  auto global_lock = global_critical_region_.Acquire();
  std::fill(watched_vertex_uploads_.begin(), watched_vertex_uploads_.end(), uint64_t(0));'''),
        ('''  watch_range_pools_.clear();
  SetSystemPageBlocksValidWithGpuDataWritten();''', '''  watch_range_pools_.clear();
  {
    auto global_lock = global_critical_region_.Acquire();
    std::fill(watched_vertex_uploads_.begin(), watched_vertex_uploads_.end(), uint64_t(0));
  }
  SetSystemPageBlocksValidWithGpuDataWritten();'''),
        ('''      gpu_written = written_by_gpu ? (gpu_written | valid_bits) : (gpu_written & ~valid_bits);''',
         '''      gpu_written = written_by_gpu ? (gpu_written | valid_bits) : (gpu_written & ~valid_bits);
      if (!watched_vertex_uploads_.empty()) {
        uint64_t& vertex_uploads = watched_vertex_uploads_[i];
        // A later upload by any other consumer or GPU write replaces provenance.
        if (!written_by_gpu && current_upload_source_ == UploadSource::kVertex) {
          vertex_uploads |= valid_bits;
        } else {
          vertex_uploads &= ~valid_bits;
        }
      }'''),
        ('''    for (const std::pair<uint32_t, uint32_t>& range : merged_ranges) {
      uint32_t page_first = range.first >> page_size_log2_;''', '''    const bool use_vertex_residency = source == UploadSource::kVertex &&
                                      vertex_residency_enabled_ && !watched_vertex_uploads_.empty();
    if (use_vertex_residency && merged_ranges.size() == 1) {
      const auto [start, length] = merged_ranges.front();
      const uint32_t first_page = start >> page_size_log2_;
      const uint32_t last_page = (start + length - 1) >> page_size_log2_;
      if ((first_page >> 6) == (last_page >> 6)) {
        const uint32_t word = first_page >> 6;
        const uint64_t requested = (UINT64_MAX << (first_page & 63)) &
                                   (UINT64_MAX >> (63 - (last_page & 63)));
        if (((system_page_flags_valid_[word] | watched_vertex_uploads_[word]) & requested) ==
            requested) {
          return true;
        }
      }
    }
    for (const std::pair<uint32_t, uint32_t>& range : merged_ranges) {
      uint32_t page_first = range.first >> page_size_log2_;'''),
        ('''        uint64_t block_valid = system_page_flags_valid_[i];''',
         '''        uint64_t block_valid = system_page_flags_valid_[i];
        if (use_vertex_residency) {
          block_valid |= watched_vertex_uploads_[i];
        }'''),
        ('''    system_page_flags_valid_and_gpu_written_[i] &= ~invalidate_bits;''',
         '''    system_page_flags_valid_and_gpu_written_[i] &= ~invalidate_bits;
    if (!watched_vertex_uploads_.empty()) {
      watched_vertex_uploads_[i] &= ~invalidate_bits;
    }'''),
    ])
    patch_file(source, 'src/graphics/d3d12/shared_memory.cpp',
               'REXCVAR_DEFINE_BOOL(ch2k8_vertex_residency,', [
        ('REXCVAR_DECLARE(bool, clear_memory_page_state);',
         '''REXCVAR_DEFINE_BOOL(ch2k8_vertex_residency, false, "GPU/CH2K8",
                    "Reuse watched vertex uploads across D3D12 frame refreshes")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, clear_memory_page_state);'''),
        ('  InitializeCommon();', '''  InitializeCommon();
  if (REXCVAR_GET(ch2k8_vertex_residency)) {
    InitializeVertexResidency();
    SetVertexResidencyEnabled(!REXCVAR_GET(ch2k8_compare_shared_page_refresh));
  }'''),
        ('''    refresh = ((frame + 1) / kFramesPerPhase & 1) == 0;
''', '''    const bool reference = ((frame + 1) / kFramesPerPhase & 1) == 0;
    if (REXCVAR_GET(ch2k8_vertex_residency)) {
      SetVertexResidencyEnabled(!reference);
      // Keep the stock refresh in both phases. Only vertex requests can reuse pages.
      refresh = true;
    } else {
      refresh = reference;
    }
'''),
    ])
