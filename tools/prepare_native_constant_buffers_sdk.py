"""Retain unchanged D3D12 draw constants and bindless index tables."""

from prepare_native_assets_sdk import ROOT, once
from prepare_native_draw_sdk import patch_file


def patch_native_constant_buffers_header(text):
    if 'NativeConstantBuffers native_constant_buffers_' in text:
        return text
    text = once(text, '#include <rex/graphics/d3d12/pipeline_cache.h>',
                '#include <rex/graphics/d3d12/pipeline_cache.h>\n'
                '#include <rex/graphics/d3d12/native_constant_buffers.h>')
    return once(text, '''    bool up_to_date;
  };
  ConstantBufferBinding cbuffer_binding_system_;''', '''    bool up_to_date;
    bool persistent = false;
  };
  uint8_t* RequestDrawConstants(NativeConstantBuffers::Kind kind, size_t bytes,
                                ConstantBufferBinding& binding);
  NativeConstantBuffers native_constant_buffers_;
  uint64_t constant_descriptor_revision_ = 0;
  ConstantBufferBinding cbuffer_binding_system_;''')


def patch_native_constant_buffers_processor(text):
    if 'uint8_t* D3D12CommandProcessor::RequestDrawConstants(' in text:
        return text
    edits = [
        ('''    if (frame_open_) {
      uint32_t float_constant_index''', '''    if (frame_open_ || cbuffer_binding_float_vertex_.persistent ||
        cbuffer_binding_float_pixel_.persistent) {
      uint32_t float_constant_index'''),
        ('''    if (frame_open_) {
      uint32_t first_float_constant''', '''    if (frame_open_ || cbuffer_binding_float_vertex_.persistent ||
        cbuffer_binding_float_pixel_.persistent) {
      uint32_t first_float_constant'''),
        ('''    // Reset bindings that depend on the data stored in the pools.
    std::memset(current_float_constant_map_vertex_, 0, sizeof(current_float_constant_map_vertex_));
    std::memset(current_float_constant_map_pixel_, 0, sizeof(current_float_constant_map_pixel_));
    cbuffer_binding_system_.up_to_date = false;
    cbuffer_binding_float_vertex_.up_to_date = false;
    cbuffer_binding_float_pixel_.up_to_date = false;
    cbuffer_binding_bool_loop_.up_to_date = false;
    cbuffer_binding_fetch_.up_to_date = false;''', '''    const bool keep_constants = shared_memory_->ConstantBuffersEnabled();
    const auto keep_binding = [&](ConstantBufferBinding& binding) {
      binding.up_to_date = keep_constants && binding.persistent && binding.up_to_date;
    };
    keep_binding(cbuffer_binding_system_);
    keep_binding(cbuffer_binding_float_vertex_);
    keep_binding(cbuffer_binding_float_pixel_);
    keep_binding(cbuffer_binding_bool_loop_);
    keep_binding(cbuffer_binding_fetch_);
    if (!cbuffer_binding_float_vertex_.up_to_date) {
      std::memset(current_float_constant_map_vertex_, 0, sizeof(current_float_constant_map_vertex_));
    }
    if (!cbuffer_binding_float_pixel_.up_to_date) {
      std::memset(current_float_constant_map_pixel_, 0, sizeof(current_float_constant_map_pixel_));
    }'''),
        ('''    if (bindless_resources_used_) {
      cbuffer_binding_descriptor_indices_vertex_.up_to_date = false;
      cbuffer_binding_descriptor_indices_pixel_.up_to_date = false;
    } else {
      draw_view_bindful_heap_index_''', '''    if (bindless_resources_used_) {
      keep_binding(cbuffer_binding_descriptor_indices_vertex_);
      keep_binding(cbuffer_binding_descriptor_indices_pixel_);
    } else {
      draw_view_bindful_heap_index_'''),
        ('''      constant_buffer_pool_->ClearCache();

      texture_cache_->ClearCache();''', '''      constant_buffer_pool_->ClearCache();
      native_constant_buffers_.Clear();
      for (auto* binding : {&cbuffer_binding_system_, &cbuffer_binding_float_vertex_,
                            &cbuffer_binding_float_pixel_, &cbuffer_binding_bool_loop_,
                            &cbuffer_binding_fetch_, &cbuffer_binding_descriptor_indices_vertex_,
                            &cbuffer_binding_descriptor_indices_pixel_}) {
        binding->persistent = false;
        binding->up_to_date = false;
      }

      texture_cache_->ClearCache();'''),
        ('''  constant_buffer_pool_.reset();''', '''  constant_buffer_pool_.reset();
  native_constant_buffers_.Clear();
  cbuffer_binding_system_.persistent = false;
  cbuffer_binding_float_vertex_.persistent = false;
  cbuffer_binding_float_pixel_.persistent = false;
  cbuffer_binding_bool_loop_.persistent = false;
  cbuffer_binding_fetch_.persistent = false;
  cbuffer_binding_descriptor_indices_vertex_.persistent = false;
  cbuffer_binding_descriptor_indices_pixel_.persistent = false;'''),
        ('''  const bool bindings_current = descriptor_inputs_current &&''', '''  if (bindless_resources_used_ &&
      (cbuffer_binding_descriptor_indices_vertex_.persistent ||
       cbuffer_binding_descriptor_indices_pixel_.persistent) &&
      constant_descriptor_revision_ != texture_cache_->descriptor_revision()) {
    cbuffer_binding_descriptor_indices_vertex_.up_to_date = false;
    cbuffer_binding_descriptor_indices_pixel_.up_to_date = false;
  }
  const bool bindings_current = descriptor_inputs_current &&'''),
        ('''bool D3D12CommandProcessor::UpdateBindings(''', '''uint8_t* D3D12CommandProcessor::RequestDrawConstants(
    NativeConstantBuffers::Kind kind, size_t bytes, ConstantBufferBinding& binding) {
  const bool descriptor = kind == NativeConstantBuffers::Kind::VertexDescriptors ||
                          kind == NativeConstantBuffers::Kind::PixelDescriptors;
  if (shared_memory_->ConstantBuffersEnabled()) {
    auto* data = native_constant_buffers_.Request(GetD3D12Provider().GetDevice(), kind, bytes,
                                                 submission_completed_, submission_current_,
                                                 binding.address);
    if (data) {
      binding.persistent = true;
      shared_memory_->CountDrawConstantUpload(bytes, true, descriptor);
      return data;
    }
  }
  const size_t allocation_bytes = bytes ? bytes : (descriptor ? sizeof(uint32_t) : 4 * sizeof(float));
  auto* data = constant_buffer_pool_->Request(frame_current_, allocation_bytes,
      D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT, nullptr, nullptr, &binding.address);
  if (data) {
    native_constant_buffers_.Retire(kind, submission_current_);
    binding.persistent = false;
    shared_memory_->CountDrawConstantUpload(bytes, false, descriptor);
  }
  return data;
}

bool D3D12CommandProcessor::UpdateBindings('''),
        ('''    uint8_t* system_constants = constant_buffer_pool_->Request(
        frame_current_, sizeof(system_constants_), D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT,
        nullptr, nullptr, &cbuffer_binding_system_.address);''',
         '''    uint8_t* system_constants = RequestDrawConstants(NativeConstantBuffers::Kind::System,
        sizeof(system_constants_), cbuffer_binding_system_);'''),
        ('''    uint8_t* bool_loop_constants = constant_buffer_pool_->Request(
        frame_current_, kBoolLoopConstantsSize, D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT,
        nullptr, nullptr, &cbuffer_binding_bool_loop_.address);''',
         '''    uint8_t* bool_loop_constants = RequestDrawConstants(NativeConstantBuffers::Kind::BoolLoop,
        kBoolLoopConstantsSize, cbuffer_binding_bool_loop_);'''),
        ('''    uint8_t* fetch_constants = constant_buffer_pool_->Request(
        frame_current_, kFetchConstantsSize, D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT,
        nullptr, nullptr, &cbuffer_binding_fetch_.address);''',
         '''    uint8_t* fetch_constants = RequestDrawConstants(NativeConstantBuffers::Kind::Fetch,
        kFetchConstantsSize, cbuffer_binding_fetch_);'''),
        ('''      cbuffer_binding_descriptor_indices_pixel_.up_to_date = true;
      current_graphics_root_up_to_date_ &= ~(1u << kRootParameter_Bindless_DescriptorIndicesPixel);
    }
  } else {''', '''      cbuffer_binding_descriptor_indices_pixel_.up_to_date = true;
      current_graphics_root_up_to_date_ &= ~(1u << kRootParameter_Bindless_DescriptorIndicesPixel);
    }
    constant_descriptor_revision_ = texture_cache_->descriptor_revision();
  } else {'''),
    ]
    for side in ('vertex', 'pixel'):
        kind = side.capitalize()
        edits += [
            (f'''    uint8_t* float_constants = constant_buffer_pool_->Request(
        frame_current_, sizeof(float) * 4 * std::max(float_constant_count_{side}, uint32_t(1)),
        D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT, nullptr, nullptr,
        &cbuffer_binding_float_{side}_.address);''',
             f'''    uint8_t* float_constants = RequestDrawConstants(NativeConstantBuffers::Kind::{kind},
        sizeof(float) * 4 * float_constant_count_{side}, cbuffer_binding_float_{side}_);'''),
            (f'''      uint32_t* descriptor_indices = reinterpret_cast<uint32_t*>(constant_buffer_pool_->Request(
          frame_current_,
          std::max(texture_count_{side} + sampler_count_{side}, size_t(1)) * sizeof(uint32_t),
          D3D12_CONSTANT_BUFFER_DATA_PLACEMENT_ALIGNMENT, nullptr, nullptr,
          &cbuffer_binding_descriptor_indices_{side}_.address));''',
             f'''      auto* descriptor_indices = reinterpret_cast<uint32_t*>(RequestDrawConstants(
          NativeConstantBuffers::Kind::{kind}Descriptors,
          (texture_count_{side} + sampler_count_{side}) * sizeof(uint32_t),
          cbuffer_binding_descriptor_indices_{side}_));'''),
        ]
    for old, new in edits:
        text = once(text, old, new)
    return text


def patch_native_float_payload_header(text):
    if 'bool UploadDrawFloatConstants(' in text:
        return text
    return once(text, '  NativeConstantBuffers native_constant_buffers_;',
                '''  bool UploadDrawFloatConstants(NativeConstantBuffers::Kind kind, uint32_t count,
                                const uint32_t* registers, const uint64_t* bitmap,
                                ConstantBufferBinding& binding);
  NativeConstantBuffers native_constant_buffers_;''')


def patch_native_float_payload_processor(text):
    if 'bool D3D12CommandProcessor::UploadDrawFloatConstants(' in text:
        return text
    text = once(text, 'bool D3D12CommandProcessor::UpdateBindings(', '''bool D3D12CommandProcessor::UploadDrawFloatConstants(
    NativeConstantBuffers::Kind kind, uint32_t count, const uint32_t* registers,
    const uint64_t* bitmap, ConstantBufferBinding& binding) {
  const size_t bytes = size_t(count) * 4 * sizeof(float);
  if (shared_memory_->ConstantBuffersEnabled() && count && count <= 256) {
    std::array<uint8_t, 256 * 4 * sizeof(float)> packed;
    ch2k8::PackFloatConstants(packed.data(), registers, bitmap);
    bool hit;
    if (native_constant_buffers_.FindOrUploadFloat(GetD3D12Provider().GetDevice(), kind,
            packed.data(), bytes, submission_completed_, submission_current_, binding.address,
            hit)) {
      binding.persistent = true;
      shared_memory_->CountDrawConstantUpload(hit ? 0 : bytes, true, false);
      return true;
    }
    auto* destination = RequestDrawConstants(kind, bytes, binding);
    if (!destination) {
      return false;
    }
    std::memcpy(destination, packed.data(), bytes);
    return true;
  }
  auto* destination = RequestDrawConstants(kind, bytes, binding);
  if (!destination) {
    return false;
  }
  if (count) {
    ch2k8::PackFloatConstants(destination, registers, bitmap);
  }
  return true;
}

bool D3D12CommandProcessor::UpdateBindings(''')
    vertex_begin = text.index('    uint8_t* float_constants = RequestDrawConstants(NativeConstantBuffers::Kind::Vertex,')
    vertex_end = text.index('    cbuffer_binding_float_vertex_.up_to_date = true;', vertex_begin)
    text = text[:vertex_begin] + '''    if (!UploadDrawFloatConstants(NativeConstantBuffers::Kind::Vertex,
            float_constant_count_vertex, &regs[XE_GPU_REG_SHADER_CONSTANT_000_X],
            float_constant_map_vertex.float_bitmap, cbuffer_binding_float_vertex_)) {
      return false;
    }
''' + text[vertex_end:]
    pixel_begin = text.index('    uint8_t* float_constants = RequestDrawConstants(NativeConstantBuffers::Kind::Pixel,')
    pixel_end = text.index('    cbuffer_binding_float_pixel_.up_to_date = true;', pixel_begin)
    return text[:pixel_begin] + '''    const auto* pixel_bitmap = pixel_shader
        ? pixel_shader->constant_register_map().float_bitmap : nullptr;
    if (!UploadDrawFloatConstants(NativeConstantBuffers::Kind::Pixel,
            float_constant_count_pixel, &regs[XE_GPU_REG_SHADER_CONSTANT_256_X],
            pixel_bitmap, cbuffer_binding_float_pixel_)) {
      return false;
    }
''' + text[pixel_end:]


def prepare_native_constant_buffers(source):
    path = source / 'include/rex/graphics/d3d12/native_constant_buffers.h'
    data = (ROOT / 'port/sdk_patches/native_constant_buffers.h').read_bytes()
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)
    edits = [
        ('include/rex/graphics/d3d12/command_processor.h',
         lambda text: patch_native_float_payload_header(patch_native_constant_buffers_header(text))),
        ('src/graphics/d3d12/command_processor.cpp',
         lambda text: patch_native_float_payload_processor(patch_native_constant_buffers_processor(text))),
    ]
    for name, patch in edits:
        path = source / name
        text = path.read_text(encoding='utf-8')
        updated = patch(text)
        if updated != text:
            path.write_text(updated, encoding='utf-8', newline='\n')
    patch_file(source, 'include/rex/graphics/d3d12/shared_memory.h',
               'bool ConstantBuffersEnabled() const', [
        ('''  bool DrawReuseEnabled() const { return draw_reuse_enabled_; }''',
         '''  bool DrawReuseEnabled() const { return draw_reuse_enabled_; }
  bool ConstantBuffersEnabled() const { return constant_buffers_enabled_; }
  void CountDrawConstantUpload(size_t bytes, bool persistent, bool descriptor) {
    if (compare_constant_buffers_ && page_refresh_comparison_.measuring) {
      auto& phase = page_refresh_comparison_;
      phase.constant_upload_bytes += bytes;
      if (bytes || !persistent) {
        ++phase.constant_uploads;
        phase.descriptor_rebuilds += descriptor;
        phase.persistent_uploads += persistent;
      }
    }
  }'''),
        ('    return compare_draw_reuse_ && page_refresh_comparison_.measuring && SampleDraw();',
         '''    return (compare_draw_reuse_ || compare_constant_buffers_) &&
           page_refresh_comparison_.measuring && SampleDraw();'''),
        ('    uint64_t skipped_bindings = 0;', '''    uint64_t skipped_bindings = 0;
    uint64_t constant_upload_bytes = 0;
    uint64_t constant_uploads = 0;
    uint64_t descriptor_rebuilds = 0;
    uint64_t persistent_uploads = 0;'''),
        ('  bool compare_draw_reuse_ = false;', '''  bool compare_draw_reuse_ = false;
  bool constant_buffers_enabled_ = false;
  bool compare_constant_buffers_ = false;'''),
    ])
    patch_file(source, 'src/graphics/d3d12/shared_memory.cpp',
               'REXCVAR_DEFINE_BOOL(ch2k8_constant_buffers,', [
        ('REXCVAR_DECLARE(bool, clear_memory_page_state);', '''REXCVAR_DEFINE_BOOL(ch2k8_constant_buffers, false, "GPU/CH2K8",
                    "Retain unchanged draw constants and descriptor tables between D3D12 frames")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_compare_constant_buffers, false, "GPU/CH2K8",
                    "Alternate D3D12 constant storage in a benchmark")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, clear_memory_page_state);'''),
        ('  InitializeCommon();', '''  InitializeCommon();
  compare_constant_buffers_ = REXCVAR_GET(ch2k8_compare_constant_buffers);
  constant_buffers_enabled_ = REXCVAR_GET(ch2k8_constant_buffers) && !compare_constant_buffers_;'''),
        ('''  if (compare_draw_reuse_ || compare_native_primitives_ ||''',
         '''  if (compare_constant_buffers_ || compare_draw_reuse_ || compare_native_primitives_ ||'''),
        ('''      if (compare_draw_reuse_) {
        REXGPU_INFO("CH2K8 draw reuse phase:''', '''      if (compare_constant_buffers_) {
        REXGPU_INFO("CH2K8 constant phase: phase={} bytes={} uploads={} descriptors={} persistent={}",
                    phase, comparison.constant_upload_bytes, comparison.constant_uploads,
                    comparison.descriptor_rebuilds, comparison.persistent_uploads);
      }
      if (compare_draw_reuse_ || compare_constant_buffers_) {
        REXGPU_INFO("CH2K8 draw reuse phase:'''),
        ('''    if (compare_draw_reuse_) {
      draw_reuse_enabled_ = !reference;''', '''    if (compare_constant_buffers_) {
      constant_buffers_enabled_ = !reference;
    } else if (compare_draw_reuse_) {
      draw_reuse_enabled_ = !reference;'''),
    ])
