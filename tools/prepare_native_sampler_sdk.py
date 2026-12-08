"""Cache sampler words for unchanged D3D12 texture fetch and shader inputs."""

from prepare_native_assets_sdk import once


def prepare_native_sampler(source):
    header = source / 'include/rex/graphics/d3d12/texture_cache.h'
    implementation = source / 'src/graphics/d3d12/texture_cache.cpp'
    declaration = header.read_text(encoding='utf-8')
    body = implementation.read_text(encoding='utf-8')
    if 'struct SamplerParameterCacheEntry' not in declaration:
        declaration = once(declaration, '  static constexpr uint32_t kLoadGuestXThreadsPerGroupLog2 = 2;',
                           '''  struct SamplerParameterCacheEntry {
    xenos::xe_gpu_texture_fetch_t fetch{};
    std::array<uint8_t, 4> filters{};
    int32_t anisotropic_override = 0;
    bool valid = false;
    SamplerParameters parameters{};
  };
  mutable std::array<SamplerParameterCacheEntry, 32> sampler_parameter_cache_{};

  static constexpr uint32_t kLoadGuestXThreadsPerGroupLog2 = 2;''')
        header.write_text(declaration, encoding='utf-8', newline='\n')
    if 'REXCVAR_DEFINE_BOOL(ch2k8_native_sampler_cache,' in body:
        return
    body = once(body, 'namespace rex::graphics::d3d12 {',
                '''REXCVAR_DEFINE_BOOL(ch2k8_native_sampler_cache, false, "GPU/CH2K8",
                    "Reuse D3D12 sampler parameters when the inputs are unchanged")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

namespace rex::graphics::d3d12 {''')
    body = once(body, '''  xenos::xe_gpu_texture_fetch_t fetch = regs.GetTextureFetch(binding.fetch_constant);

  SamplerParameters parameters;''',
                '''  xenos::xe_gpu_texture_fetch_t fetch = regs.GetTextureFetch(binding.fetch_constant);
  const int32_t anisotropic_override = REXCVAR_GET(anisotropic_override);
  const bool cache_enabled = REXCVAR_GET(ch2k8_native_sampler_cache);
  SamplerParameterCacheEntry* entry = nullptr;
  std::array<uint8_t, 4> filters;
  if (cache_enabled) {
    filters = {uint8_t(binding.mag_filter), uint8_t(binding.min_filter),
               uint8_t(binding.mip_filter), uint8_t(binding.aniso_filter)};
    entry = &sampler_parameter_cache_[binding.fetch_constant];
    if (entry->valid && entry->anisotropic_override == anisotropic_override &&
        entry->filters == filters && std::memcmp(&entry->fetch, &fetch, sizeof(fetch)) == 0) {
      return entry->parameters;
    }
  }

  SamplerParameters parameters;''')
    body = once(body, '  int32_t anisotropic_override = REXCVAR_GET(anisotropic_override);\n', '')
    body = once(body, '''  parameters.mip_base_map = mip_base_map;

  return parameters;''',
                '''  parameters.mip_base_map = mip_base_map;

  if (entry) {
    *entry = {fetch, filters, anisotropic_override, true, parameters};
  }
  return parameters;''')
    implementation.write_text(body, encoding='utf-8', newline='\n')
