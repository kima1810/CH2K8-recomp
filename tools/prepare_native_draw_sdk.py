"""Specialize common D3D12 draw records and batch export residency requests."""

from prepare_native_assets_sdk import once


def patch_file(source, name, marker, edits):
    path = source / name
    body = path.read_text(encoding='utf-8')
    if marker in body:
        return
    for old, new in edits:
        body = once(body, old, new)
    path.write_text(body, encoding='utf-8', newline='\n')


def prepare_native_draw(source):
    patch_file(source, 'include/rex/graphics/d3d12/deferred_command_list.h',
               '  void DrawGuestIndexed(', [
        ('  void D3DDrawIndexedInstanced(', '''  // Guest DMA draws have one instance and zero base offsets.
  void DrawGuestIndexed(const D3D12_INDEX_BUFFER_VIEW& view, UINT index_count, UINT first_index) {
    auto& args = *reinterpret_cast<DrawGuestIndexedArguments*>(
        WriteCommand(Command::kDrawGuestIndexed, sizeof(DrawGuestIndexedArguments)));
    args = {view, index_count, first_index};
  }

  void D3DDrawIndexedInstanced('''),
        ('    kD3DDrawIndexedInstanced,', '''    kDrawGuestIndexed,
    kD3DDrawIndexedInstanced,'''),
        ('  struct D3DDrawIndexedInstancedArguments {', '''  struct DrawGuestIndexedArguments {
    D3D12_INDEX_BUFFER_VIEW view;
    UINT index_count;
    UINT first_index;
  };

  struct D3DDrawIndexedInstancedArguments {'''),
    ])
    patch_file(source, 'src/graphics/d3d12/deferred_command_list.cpp',
               'case Command::kDrawGuestIndexed:', [
        ('  ID3D12PipelineState* current_pipeline_state = nullptr;',
         '''  ID3D12PipelineState* current_pipeline_state = nullptr;
  D3D12_INDEX_BUFFER_VIEW current_index_view = {};'''),
        ('      case Command::kD3DDrawIndexedInstanced: {', '''      case Command::kDrawGuestIndexed: {
        const auto& args = *reinterpret_cast<const DrawGuestIndexedArguments*>(stream);
        if (current_index_view.BufferLocation != args.view.BufferLocation ||
            current_index_view.SizeInBytes != args.view.SizeInBytes ||
            current_index_view.Format != args.view.Format) {
          command_list->IASetIndexBuffer(&args.view);
          current_index_view = args.view;
        }
        if (current_pipeline_state != nullptr) {
          command_list->DrawIndexedInstanced(args.index_count, 1, args.first_index, 0, 0);
        }
      } break;
      case Command::kD3DDrawIndexedInstanced: {'''),
        ('''        command_list->IASetIndexBuffer(view->Format != DXGI_FORMAT_UNKNOWN ? view : nullptr);''',
         '''        command_list->IASetIndexBuffer(view->Format != DXGI_FORMAT_UNKNOWN ? view : nullptr);
        current_index_view = *view;'''),
    ])
    patch_file(source, 'include/rex/graphics/d3d12/shared_memory.h',
               'constexpr auto kReadState', [
        ('''    CommitUAVWritesAndTransitionBuffer(D3D12_RESOURCE_STATE_INDEX_BUFFER |
                                       D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
                                       D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);''',
         '''    constexpr auto kReadState = D3D12_RESOURCE_STATE_INDEX_BUFFER |
                                D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
                                D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
    if (buffer_state_ != kReadState) {
      CommitUAVWritesAndTransitionBuffer(kReadState);
    }'''),
    ])
    path = source / 'src/graphics/d3d12/command_processor.cpp'
    body = path.read_text(encoding='utf-8')
    updated = patch_draw_command_processor(body)
    if updated != body:
        path.write_text(updated, encoding='utf-8', newline='\n')


def patch_draw_command_processor(body):
    if 'REXCVAR_DEFINE_BOOL(ch2k8_native_draw_records,' in body:
        return body
    edits = [
        ('REXCVAR_DEFINE_BOOL(d3d12_readback_memexport,', '''REXCVAR_DEFINE_BOOL(ch2k8_native_draw_records, false, "GPU/CH2K8",
                    "Record ordinary guest DMA indexed draws as one D3D12 command")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_batch_memexport_residency, false, "GPU/CH2K8",
                    "Request small groups of known shader export ranges together")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(d3d12_readback_memexport,'''),
        ('''  memexport_ranges_.clear();
  if (memexport_used_vertex) {''', '''  if (memexport_used) {
    memexport_ranges_.clear();
    if (memexport_used_vertex) {'''),
        ('''    draw_util::AddMemExportRanges(regs, *vertex_shader, memexport_ranges_);
  }
  if (memexport_used_pixel) {
    draw_util::AddMemExportRanges(regs, *pixel_shader, memexport_ranges_);
  }
  for (const draw_util::MemExportRange& memexport_range : memexport_ranges_) {
    if (!shared_memory_->RequestRange(memexport_range.base_address_dwords << 2,
                                      memexport_range.size_bytes,
                                      SharedMemory::UploadSource::kMemexport)) {
      REXGPU_ERROR(
          "Failed to request memexport stream at 0x{:08X} (size {}) in the "
          "shared memory",
          memexport_range.base_address_dwords << 2, memexport_range.size_bytes);
      return false;
    }
  }
  if (memexport_used && memexport_ranges_.empty()) {
    if (!shared_memory_->RequestRange(0, SharedMemory::kBufferSize, SharedMemory::UploadSource::kMemexport)) {
      REXGPU_ERROR(
          "Failed to request full shared memory residency for unresolved "
          "memexport destinations");
      return false;
    }
  }''', '''      draw_util::AddMemExportRanges(regs, *vertex_shader, memexport_ranges_);
    }
    if (memexport_used_pixel) {
      draw_util::AddMemExportRanges(regs, *pixel_shader, memexport_ranges_);
    }

    // Batch only residency. Keep the original ranges and order for GPU write
    // notifications, watch callbacks and optional CPU readback.
    std::pair<uint32_t, uint32_t> ranges[4];
    if (memexport_ranges_.empty()) {
      if (!shared_memory_->RequestRange(0, SharedMemory::kBufferSize,
                                        SharedMemory::UploadSource::kMemexport)) {
        REXGPU_ERROR("Failed to request full shared memory residency for unresolved "
                     "memexport destinations");
        return false;
      }
    } else if (memexport_ranges_.size() > 1 && memexport_ranges_.size() <= std::size(ranges) &&
               REXCVAR_GET(ch2k8_batch_memexport_residency)) {
      for (size_t i = 0; i < memexport_ranges_.size(); ++i) {
        ranges[i] = {memexport_ranges_[i].base_address_dwords << 2,
                     memexport_ranges_[i].size_bytes};
      }
      if (!shared_memory_->RequestRanges(ranges, memexport_ranges_.size(),
                                         SharedMemory::UploadSource::kMemexport)) {
        REXGPU_ERROR("Failed to request shared memory residency for {} memexport streams",
                     memexport_ranges_.size());
        return false;
      }
    } else {
      for (const draw_util::MemExportRange& range : memexport_ranges_) {
        if (!shared_memory_->RequestRange(range.base_address_dwords << 2, range.size_bytes,
                                          SharedMemory::UploadSource::kMemexport)) {
          REXGPU_ERROR("Failed to request memexport stream at 0x{:08X} (size {}) in shared memory",
                       range.base_address_dwords << 2, range.size_bytes);
          return false;
        }
      }
    }
  }'''),
        ('''  // Draw.
  if (primitive_processing_result.index_buffer_type ==''', '''  // Ordinary indexed DMA draws never need the memexport scratch copy.
  if (!memexport_used && !primitive_processing_result.IsTessellated() &&
      primitive_processing_result.index_buffer_type ==
          PrimitiveProcessor::ProcessedIndexBufferType::kGuestDMA &&
      REXCVAR_GET(ch2k8_native_draw_records)) {
    const UINT index_count = primitive_processing_result.host_draw_vertex_count;
    const bool index_16bit =
        primitive_processing_result.host_index_format == xenos::IndexFormat::kInt16;
    const UINT index_size_shift = index_16bit ? 1 : 2;
    const UINT index_bytes = index_count << index_size_shift;
    const uint32_t index_base = primitive_processing_result.guest_index_base;
    // The primitive processor requests the original range first. A view
    // contained in its first D3D12 tile can share that already mapped tile
    // with other draws, even when their byte offsets and index counts differ.
    constexpr uint32_t kIndexTileBytes = D3D12_TILED_RESOURCE_TILE_SIZE_IN_BYTES;
    const UINT tile_offset = index_base & (kIndexTileBytes - 1);
    const bool use_tile_view = index_bytes != 0 && index_bytes <= kIndexTileBytes - tile_offset;
    const UINT view_offset = use_tile_view ? tile_offset : 0;
    const D3D12_INDEX_BUFFER_VIEW view = {
        shared_memory_->GetGPUAddress() + (index_base - view_offset),
        use_tile_view ? kIndexTileBytes : index_bytes,
        index_16bit ? DXGI_FORMAT_R16_UINT : DXGI_FORMAT_R32_UINT};
    shared_memory_->UseForReading();
    if (!barriers_.empty()) {
      SubmitBarriers();
    }
    PROFILE_DRAW_CALL();
    PROFILE_VERTICES(index_count);
    deferred_command_list_.DrawGuestIndexed(view, index_count, view_offset >> index_size_shift);
    return true;
  }

  // Draw.
  if (primitive_processing_result.index_buffer_type =='''),
    ]
    for old, new in edits:
        body = once(body, old, new)
    return body
