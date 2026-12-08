"""Skip repeated D3D12 state, descriptor, and texture work on steady draws."""

from prepare_native_assets_sdk import once
from prepare_native_draw_sdk import patch_file


def patch_draw_reuse_header(text):
    if 'struct DescriptorReuseState' in text:
        return text
    text = once(text, '                      ID3D12RootSignature* root_signature, bool shared_memory_is_uav);',
                '''                      ID3D12RootSignature* root_signature, bool shared_memory_is_uav,
                      bool reuse_descriptor_inputs);''')
    return once(text, '  uint64_t current_float_constant_map_vertex_[4];', '''  struct DescriptorReuseState {
    const D3D12Shader* vertex = nullptr;
    const D3D12Shader* pixel = nullptr;
    uint64_t texture_revision = 0;
    int32_t anisotropy = 0;
    uint32_t fetch_mask = 0;
  } descriptor_reuse_;
  uint32_t descriptor_dirty_fetches_ = UINT32_MAX;
  bool reuse_draw_inputs_ = false;
  uint64_t current_float_constant_map_vertex_[4];''')


def patch_draw_reuse_processor(text):
    if 'const bool descriptor_inputs_current' in text:
        return text
    edits = [
        ('''  CommandProcessor::WriteRegister(index, value);

  if (index >= XE_GPU_REG_SHADER_CONSTANT_000_X''', '''  if (reuse_draw_inputs_) {
    // These known state registers have no writeback, coherency, or gamma side effects.
    switch (index) {
      case XE_GPU_REG_PA_SU_SC_MODE_CNTL:
      case XE_GPU_REG_PA_CL_CLIP_CNTL:
      case XE_GPU_REG_RB_DEPTHCONTROL:
      case XE_GPU_REG_RB_COLORCONTROL:
      case XE_GPU_REG_RB_SURFACE_INFO:
      case XE_GPU_REG_RB_MODECONTROL:
      case XE_GPU_REG_VGT_DRAW_INITIATOR:
      case XE_GPU_REG_VGT_DMA_BASE:
      case XE_GPU_REG_VGT_DMA_SIZE:
        const_cast<volatile uint32_t&>(register_file_->values[index]) = value;
        return;
      default:
        break;
    }
  }
  CommandProcessor::WriteRegister(index, value);

  if (index >= XE_GPU_REG_SHADER_CONSTANT_000_X'''),
        ('''    cbuffer_binding_fetch_.up_to_date = false;
    if (texture_cache_ != nullptr)''', '''    cbuffer_binding_fetch_.up_to_date = false;
    descriptor_dirty_fetches_ |= uint32_t(1) <<
        ((index - XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0) / 6);
    if (texture_cache_ != nullptr)'''),
        ('''      if (texture_mask) {
        cbuffer_binding_fetch_.up_to_date = false;''', '''      if (texture_mask) {
        descriptor_dirty_fetches_ |= texture_mask;
        cbuffer_binding_fetch_.up_to_date = false;'''),
        ('''    uint32_t last_fetch_dword = end_index - XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0;
    if (texture_cache_)''', '''    uint32_t last_fetch_dword = end_index - XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0;
    descriptor_dirty_fetches_ |= (UINT32_MAX << (first_fetch_dword / 6)) &
                                 (UINT32_MAX >> (31 - last_fetch_dword / 6));
    if (texture_cache_)'''),
        ('''  if (!pipeline_cache_->ConfigurePipeline(
''', '''  reuse_draw_inputs_ = shared_memory_->DrawReuseEnabled();
  using DrawClock = std::chrono::steady_clock;
  const bool sample_draw_reuse = shared_memory_->ShouldSampleDrawReuse();
  const auto sample_pipeline_start = sample_draw_reuse ? DrawClock::now() : DrawClock::time_point{};
  if (!pipeline_cache_->ConfigurePipeline(
'''),
        ('''          bound_depth_and_color_render_target_formats, &pipeline_handle, &root_signature))''',
         '''          bound_depth_and_color_render_target_formats, &pipeline_handle, &root_signature,
          reuse_draw_inputs_))'''),
        ('''  texture_cache_->RequestTextures(used_texture_mask);''', '''  const auto sample_texture_start = sample_draw_reuse ? DrawClock::now() : DrawClock::time_point{};
  texture_cache_->RequestTexturesForDraw(used_texture_mask, reuse_draw_inputs_);
  const auto sample_texture_end = sample_draw_reuse ? DrawClock::now() : DrawClock::time_point{};'''),
        ('''  if (!UpdateBindings(vertex_shader, pixel_shader, root_signature, memexport_used)) {
    return false;
  }''', '''  const auto sample_binding_start = sample_draw_reuse ? DrawClock::now() : DrawClock::time_point{};
  const bool allow_descriptor_reuse = reuse_draw_inputs_ && bindless_resources_used_ &&
                                      !memexport_used && !REXCVAR_GET(async_shader_compilation);
  const int32_t anisotropy = allow_descriptor_reuse ? REXCVAR_GET(anisotropic_override) : 0;
  const uint64_t texture_revision = allow_descriptor_reuse ? texture_cache_->descriptor_revision() : 0;
  // The host MMIO register window ends at 0x3FFF. Guest fetch updates are
  // handled by WriteRegister and WriteRegistersFromMem above.
  static_assert(XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0 > 0x3FFF);
  const bool descriptor_inputs_current = allow_descriptor_reuse &&
      descriptor_reuse_.vertex == vertex_shader && descriptor_reuse_.pixel == pixel_shader &&
      descriptor_reuse_.texture_revision == texture_revision &&
      descriptor_reuse_.anisotropy == anisotropy &&
      !(descriptor_reuse_.fetch_mask & descriptor_dirty_fetches_);
  constexpr uint32_t kAllBindlessRootParams = (1u << kRootParameter_Bindless_Count) - 1;
  const bool bindings_current = descriptor_inputs_current &&
      current_graphics_root_signature_ == root_signature &&
      (current_graphics_root_up_to_date_ & kAllBindlessRootParams) == kAllBindlessRootParams &&
      current_shared_memory_binding_is_uav_ == false &&
      cbuffer_binding_system_.up_to_date && cbuffer_binding_float_vertex_.up_to_date &&
      cbuffer_binding_float_pixel_.up_to_date && cbuffer_binding_bool_loop_.up_to_date &&
      cbuffer_binding_fetch_.up_to_date && cbuffer_binding_descriptor_indices_vertex_.up_to_date &&
      cbuffer_binding_descriptor_indices_pixel_.up_to_date;
  if (!bindings_current &&
      !UpdateBindings(vertex_shader, pixel_shader, root_signature, memexport_used,
                      descriptor_inputs_current)) {
    descriptor_reuse_.vertex = nullptr;
    return false;
  }
  if (allow_descriptor_reuse && !descriptor_inputs_current) {
    uint32_t fetch_mask = used_texture_mask;
    for (const auto& sampler : vertex_shader->GetSamplerBindingsAfterTranslation()) {
      fetch_mask |= uint32_t(1) << sampler.fetch_constant;
    }
    if (pixel_shader) {
      for (const auto& sampler : pixel_shader->GetSamplerBindingsAfterTranslation()) {
        fetch_mask |= uint32_t(1) << sampler.fetch_constant;
      }
    }
    descriptor_reuse_ = {vertex_shader, pixel_shader, texture_revision, anisotropy, fetch_mask};
    descriptor_dirty_fetches_ &= ~fetch_mask;
  } else if (!allow_descriptor_reuse) {
    descriptor_reuse_.vertex = nullptr;
  }
  if (sample_draw_reuse) {
    const auto to_ns = [](auto duration) {
      return uint64_t(std::chrono::duration_cast<std::chrono::nanoseconds>(duration).count());
    };
    shared_memory_->RecordDrawReuseSample(
        to_ns(sample_texture_start - sample_pipeline_start),
        to_ns(sample_texture_end - sample_texture_start),
        to_ns(DrawClock::now() - sample_binding_start), bindings_current);
  }'''),
        ('''                                           bool shared_memory_is_uav) {''',
         '''                                           bool shared_memory_is_uav,
                                           bool reuse_descriptor_inputs) {'''),
        ('''  if (sampler_count_vertex) {
    if (current_sampler_layout_uid_vertex_''', '''  if (sampler_count_vertex && !reuse_descriptor_inputs) {
    if (current_sampler_layout_uid_vertex_'''),
        ('''    if (sampler_count_pixel) {
      if (current_sampler_layout_uid_pixel_''', '''    if (sampler_count_pixel && !reuse_descriptor_inputs) {
      if (current_sampler_layout_uid_pixel_'''),
        ('''    if (texture_count_vertex && cbuffer_binding_descriptor_indices_vertex_.up_to_date &&''',
         '''    if (!reuse_descriptor_inputs && texture_count_vertex &&
        cbuffer_binding_descriptor_indices_vertex_.up_to_date &&'''),
        ('''    if (texture_count_pixel && cbuffer_binding_descriptor_indices_pixel_.up_to_date &&''',
         '''    if (!reuse_descriptor_inputs && texture_count_pixel &&
        cbuffer_binding_descriptor_indices_pixel_.up_to_date &&'''),
        ('''    // Reset cached state of the command list.
    ff_viewport_update_needed_''', '''    // Reset cached state of the command list.
    descriptor_reuse_.vertex = nullptr;
    reuse_draw_inputs_ = shared_memory_->DrawReuseEnabled();
    ff_viewport_update_needed_'''),
    ]
    for old, new in edits:
        text = once(text, old, new)
    return text


def prepare_textures(source):
    patch_file(source, 'include/rex/graphics/d3d12/texture_cache.h',
               'RequestTexturesForDraw(', [
        ('  void RequestTextures(uint32_t used_texture_mask) override;', '''  void RequestTextures(uint32_t used_texture_mask) override;
  void RequestTexturesForDraw(uint32_t used_texture_mask, bool reuse);
  uint64_t descriptor_revision() const { return descriptor_revision_; }'''),
        ('  void UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) override;', '''  void UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) override;

  uint64_t descriptor_revision_ = 0;
  uint64_t texture_state_revision_ = 0;
  uint64_t last_texture_submission_ = UINT64_MAX;
  uint64_t last_texture_descriptor_revision_ = 0;
  uint64_t last_texture_state_revision_ = 0;
  uint32_t last_texture_mask_ = 0;'''),
        ('''      srv_descriptors_.clear(); ++native_revision_;''', '''      srv_descriptors_.clear();
      ++native_revision_;
      ++static_cast<D3D12TextureCache&>(texture_cache()).descriptor_revision_;'''),
        ('''    D3D12_RESOURCE_STATES SetResourceState(D3D12_RESOURCE_STATES new_state) {
      if(native_resource_) {
        const auto old=native_state_; native_state_=new_state; return old;
      }
      D3D12_RESOURCE_STATES old_state = resource_state_;
      resource_state_ = new_state;
      return old_state;
    }''', '''    D3D12_RESOURCE_STATES GetResourceState() const {
      return native_resource_ ? native_state_ : resource_state_;
    }
    D3D12_RESOURCE_STATES SetResourceState(D3D12_RESOURCE_STATES new_state) {
      auto& state = native_resource_ ? native_state_ : resource_state_;
      const auto old_state = state;
      if (new_state != old_state) {
        state = new_state;
        ++static_cast<D3D12TextureCache&>(texture_cache()).texture_state_revision_;
      }
      return old_state;
    }'''),
    ])


def prepare_pipelines(source):
    patch_file(source, 'include/rex/graphics/d3d12/pipeline_cache.h',
               'struct NativePipelineKey', [
        ('''                         void** pipeline_handle_out, ID3D12RootSignature** root_signature_out);''',
         '''                         void** pipeline_handle_out, ID3D12RootSignature** root_signature_out,
                         bool reuse_draw_inputs);'''),
        ('  Pipeline* current_pipeline_ = nullptr;', '''  struct NativePipelineKey {
    D3D12Shader::D3D12Translation* vertex;
    D3D12Shader::D3D12Translation* pixel;
    std::array<uint32_t, 15> state;
    bool operator==(const NativePipelineKey&) const = default;
  };
  struct NativePipelineEntry {
    NativePipelineKey key{};
    Pipeline* pipeline = nullptr;
  };
  std::array<NativePipelineEntry, 64> native_pipelines_{};
  Pipeline* current_pipeline_ = nullptr;'''),
    ])
    path = source / 'src/graphics/d3d12/pipeline_cache.cpp'
    text = path.read_text(encoding='utf-8')
    updated = patch_draw_reuse_pipeline(text)
    if text != updated:
        path.write_text(updated, encoding='utf-8', newline='\n')


def patch_draw_reuse_pipeline(text):
    if 'NativePipelineEntry* native_entry' in text:
        return text
    edits = [
        ('  current_pipeline_ = nullptr;', '''  current_pipeline_ = nullptr;
  native_pipelines_.fill({});'''),
        ('''    ID3D12RootSignature** root_signature_out) {''',
         '''    ID3D12RootSignature** root_signature_out, bool reuse_draw_inputs) {'''),
        ('''  // Ensure shaders are translated - needed now for GetCurrentStateDescription.''',
         '''  // Only synchronous RTV draws using RT0 and no polygon offset are eligible.
  // Other render target layouts and geometry paths retain the reference setup.
  NativePipelineEntry* native_entry = nullptr;
  NativePipelineKey native_key;
  if (reuse_draw_inputs && !REXCVAR_GET(async_shader_compilation) && pixel_shader &&
      render_target_cache_.GetPath() == RenderTargetCache::Path::kHostRenderTargets &&
      (bound_depth_and_color_render_target_bits & ~3u) == 0 &&
      primitive_processing_result.host_vertex_shader_type == Shader::HostVertexShaderType::kVertex) {
    const auto& regs = register_file_;
    const auto raster = regs.Get<reg::PA_SU_SC_MODE_CNTL>();
    if (!raster.poly_offset_front_enable && !raster.poly_offset_back_enable &&
        !raster.poly_offset_para_enable) {
      // All inputs read by GetCurrentStateDescription for the admitted path.
      native_key = {vertex_shader, pixel_shader, {
          raster.value, regs[XE_GPU_REG_PA_CL_CLIP_CNTL], regs[XE_GPU_REG_RB_MODECONTROL],
          regs[XE_GPU_REG_RB_SURFACE_INFO], regs[XE_GPU_REG_SQ_PROGRAM_CNTL],
          regs[XE_GPU_REG_VGT_OUTPUT_PATH_CNTL],
          uint32_t(regs.Get<reg::VGT_DRAW_INITIATOR>().prim_type) |
              (uint32_t(primitive_processing_result.host_primitive_type) << 8) |
              (uint32_t(primitive_processing_result.host_primitive_reset_enabled) << 16) |
              (uint32_t(primitive_processing_result.host_index_format) << 17),
          normalized_depth_control.value, normalized_color_mask,
          regs[reg::RB_BLENDCONTROL::rt_register_indices[0]],
          regs[XE_GPU_REG_RB_STENCILREFMASK] & ~0xFFu,
          regs[XE_GPU_REG_RB_STENCILREFMASK_BF] & ~0xFFu,
          bound_depth_and_color_render_target_bits,
          bound_depth_and_color_render_target_formats[0],
          bound_depth_and_color_render_target_formats[1]}};
      const uintptr_t hash = (reinterpret_cast<uintptr_t>(vertex_shader) >> 4) ^
                             (reinterpret_cast<uintptr_t>(pixel_shader) >> 7) ^
                             native_key.state[9] ^ normalized_depth_control.value;
      native_entry = &native_pipelines_[hash & (native_pipelines_.size() - 1)];
      if (native_entry->pipeline && native_entry->key == native_key) {
        current_pipeline_ = native_entry->pipeline;
        *pipeline_handle_out = current_pipeline_;
        *root_signature_out = current_pipeline_->root_signature.load(std::memory_order_acquire);
        return true;
      }
    }
  }
  const auto remember_native_pipeline = [&](Pipeline* pipeline) {
    if (native_entry) {
      *native_entry = {native_key, pipeline};
    }
  };

  // Ensure shaders are translated - needed now for GetCurrentStateDescription.'''),
        ('''    *pipeline_handle_out = current_pipeline_;
    *root_signature_out = current_pipeline_->root_signature.load(std::memory_order_acquire);
    return true;
  }

  // Find an existing pipeline''', '''    remember_native_pipeline(current_pipeline_);
    *pipeline_handle_out = current_pipeline_;
    *root_signature_out = current_pipeline_->root_signature.load(std::memory_order_acquire);
    return true;
  }

  // Find an existing pipeline'''),
        ('''      current_pipeline_ = found_pipeline;
      *pipeline_handle_out''', '''      current_pipeline_ = found_pipeline;
      remember_native_pipeline(found_pipeline);
      *pipeline_handle_out'''),
        ('''  current_pipeline_ = new_pipeline;
  *pipeline_handle_out''', '''  current_pipeline_ = new_pipeline;
  remember_native_pipeline(new_pipeline);
  *pipeline_handle_out'''),
    ]
    for old, new in edits:
        text = once(text, old, new)
    return text


def prepare_draw_reuse_comparison(source):
    patch_file(source, 'include/rex/graphics/d3d12/shared_memory.h',
               'bool DrawReuseEnabled()', [
        ('  bool ShouldSamplePrimitive() {', '''  bool DrawReuseEnabled() const { return draw_reuse_enabled_; }
  bool ShouldSampleDrawReuse() {
    return compare_draw_reuse_ && page_refresh_comparison_.measuring && SampleDraw();
  }
  void RecordDrawReuseSample(uint64_t pipeline, uint64_t textures, uint64_t bindings,
                             bool skipped_bindings) {
    auto& phase = page_refresh_comparison_;
    ++phase.draw_samples;
    phase.pipeline_ns += pipeline;
    phase.texture_ns += textures;
    phase.binding_ns += bindings;
    phase.skipped_bindings += skipped_bindings;
  }
  bool ShouldSamplePrimitive() {'''),
        ('''    primitive_sample_rng_ ^= primitive_sample_rng_ << 13;''', '''    return SampleDraw();
  }
  bool SampleDraw() {
    primitive_sample_rng_ ^= primitive_sample_rng_ << 13;'''),
        ('    uint64_t primitive_mismatches = 0;', '''    uint64_t primitive_mismatches = 0;
    uint64_t draw_samples = 0;
    uint64_t pipeline_ns = 0;
    uint64_t texture_ns = 0;
    uint64_t binding_ns = 0;
    uint64_t skipped_bindings = 0;'''),
        ('  bool compare_native_primitives_ = false;', '''  bool compare_native_primitives_ = false;
  bool draw_reuse_enabled_ = false;
  bool compare_draw_reuse_ = false;'''),
    ])
    patch_file(source, 'src/graphics/d3d12/shared_memory.cpp',
               'REXCVAR_DEFINE_BOOL(ch2k8_draw_reuse,', [
        ('REXCVAR_DECLARE(bool, clear_memory_page_state);', '''REXCVAR_DEFINE_BOOL(ch2k8_draw_reuse, false, "GPU/CH2K8",
                    "Reuse steady-state D3D12 draw preparation")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_compare_draw_reuse, false, "GPU/CH2K8",
                    "Alternate draw preparation paths during a D3D12 benchmark")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, clear_memory_page_state);'''),
        ('  InitializeCommon();', '''  InitializeCommon();
  compare_draw_reuse_ = REXCVAR_GET(ch2k8_compare_draw_reuse);
  draw_reuse_enabled_ = REXCVAR_GET(ch2k8_draw_reuse) && !compare_draw_reuse_;'''),
        ('''  if (compare_native_primitives_ || REXCVAR_GET(ch2k8_compare_shared_page_refresh)) {''',
         '''  if (compare_draw_reuse_ || compare_native_primitives_ ||
      REXCVAR_GET(ch2k8_compare_shared_page_refresh)) {'''),
        ('''      comparison.measuring = false;''', '''      if (compare_draw_reuse_) {
        REXGPU_INFO("CH2K8 draw reuse phase: phase={} samples={} pipeline_ns={} texture_ns={} "
                    "binding_ns={} skipped_bindings={}",
                    phase, comparison.draw_samples, comparison.pipeline_ns,
                    comparison.texture_ns, comparison.binding_ns, comparison.skipped_bindings);
      }
      comparison.measuring = false;'''),
        ('''    if (compare_native_primitives_) {
      SetNativeIndexedPrimitivesEnabled(!reference);''', '''    if (compare_draw_reuse_) {
      draw_reuse_enabled_ = !reference;
    } else if (compare_native_primitives_) {
      SetNativeIndexedPrimitivesEnabled(!reference);'''),
    ])


def prepare_native_draw_reuse(source):
    edits = [
        ('include/rex/graphics/d3d12/command_processor.h', patch_draw_reuse_header),
        ('src/graphics/d3d12/command_processor.cpp', patch_draw_reuse_processor),
    ]
    for name, patch in edits:
        path = source / name
        text = path.read_text(encoding='utf-8')
        updated = patch(text)
        if text != updated:
            path.write_text(updated, encoding='utf-8', newline='\n')
    prepare_textures(source)
    prepare_texture_requests(source)
    prepare_pipelines(source)
    prepare_draw_reuse_comparison(source)


def prepare_texture_requests(source):
    patch_file(source, 'src/graphics/d3d12/texture_cache.cpp',
               'void D3D12TextureCache::RequestTexturesForDraw(', [
        ('void D3D12TextureCache::RequestTextures(uint32_t used_texture_mask) {', '''void D3D12TextureCache::RequestTextures(uint32_t used_texture_mask) {
  RequestTexturesForDraw(used_texture_mask, false);
}

void D3D12TextureCache::RequestTexturesForDraw(uint32_t used_texture_mask, bool reuse) {'''),
        ('''  TextureCache::RequestTextures(used_texture_mask);

  // CH2K8 visit''', '''  TextureCache::RequestTextures(used_texture_mask);
  const uint64_t submission = command_processor_.GetCurrentSubmission();
  if (reuse && last_texture_submission_ == submission && last_texture_mask_ == used_texture_mask &&
      last_texture_descriptor_revision_ == descriptor_revision_ &&
      last_texture_state_revision_ == texture_state_revision_) {
    return;
  }
  last_texture_submission_ = UINT64_MAX;
  bool cacheable = reuse;

  // CH2K8 visit'''),
        ('''    if (binding->key.dimension == xenos::DataDimension::k3D &&
        REXCVAR_GET(gpu_3d_to_2d_texture))''', '''    if (binding->key.dimension == xenos::DataDimension::k3D) {
      cacheable = false;
    }
    if (binding->key.dimension == xenos::DataDimension::k3D &&
        REXCVAR_GET(gpu_3d_to_2d_texture))'''),
        ('''    D3D12Texture* binding_texture = static_cast<D3D12Texture*>(binding->texture);
    if (binding_texture != nullptr) {
      // Will be referenced by the command list, so mark as used.
      binding_texture->MarkAsUsed();
      command_processor_.PushTransitionBarrier(
          binding_texture->resource(),
          binding_texture->SetResourceState(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
                                            D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
          D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
              D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
    }
    D3D12Texture* binding_texture_signed = static_cast<D3D12Texture*>(binding->texture_signed);
    if (binding_texture_signed != nullptr) {
      binding_texture_signed->MarkAsUsed();
      command_processor_.PushTransitionBarrier(
          binding_texture_signed->resource(),
          binding_texture_signed->SetResourceState(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
                                                   D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE),
          D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
              D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
    }
  }
}''', '''    const auto prepare_binding = [&](Texture* texture) {
      if (!texture) {
        return;
      }
      auto* native_texture = static_cast<D3D12Texture*>(texture);
      constexpr auto read_state = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE |
                                  D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
      if (!reuse || texture->last_usage_submission_index() != submission) {
        texture->MarkAsUsed();
      }
      if (!reuse || native_texture->GetResourceState() != read_state) {
        command_processor_.PushTransitionBarrier(native_texture->resource(),
            native_texture->SetResourceState(read_state), read_state);
      }
    };
    prepare_binding(binding->texture);
    prepare_binding(binding->texture_signed);
  }
  if (cacheable) {
    last_texture_submission_ = submission;
    last_texture_mask_ = used_texture_mask;
    last_texture_descriptor_revision_ = descriptor_revision_;
    last_texture_state_revision_ = texture_state_revision_;
  }
}'''),
        ('void D3D12TextureCache::UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) {',
         '''void D3D12TextureCache::UpdateTextureBindingsImpl(uint32_t fetch_constant_mask) {
  ++descriptor_revision_;'''),
        ('void D3D12TextureCache::ClearCache() {', '''void D3D12TextureCache::ClearCache() {
  ++descriptor_revision_;
  last_texture_submission_ = UINT64_MAX;'''),
    ])
