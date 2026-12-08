"""Track the fetch fields that actually affect native geometry residency."""

from prepare_native_assets_sdk import once
from prepare_native_draw_sdk import patch_file


def patch_live_geometry_processor(text):
    if 'constexpr uint32_t kVertexFetchSizeMask' in text:
        return text
    edits = [
        ('void D3D12CommandProcessor::WriteRegister(uint32_t index, uint32_t value) {', '''
// The first vertex fetch word holds type and address. Only the size field
// of the second word affects residency; endian stays visible to the shader.
constexpr uint32_t kVertexFetchSizeMask = 0x03FFFFFCu;

void D3D12CommandProcessor::WriteRegister(uint32_t index, uint32_t value) {'''),
        ('''  CommandProcessor::WriteRegister(index, value);

  if (index >= XE_GPU_REG_SHADER_CONSTANT_000_X''', '''  const bool preserve_vertex_residency = shared_memory_ && shared_memory_->VertexResidencyEnabled() &&
      index >= XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0 &&
      index <= XE_GPU_REG_SHADER_CONSTANT_FETCH_31_5 &&
      ((index - XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0) & 1) &&
      !((register_file_->values[index] ^ value) & kVertexFetchSizeMask);
  CommandProcessor::WriteRegister(index, value);

  if (index >= XE_GPU_REG_SHADER_CONSTANT_000_X'''),
        ('''    InvalidateVertexBufferResidency((index - XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0) / 2);''',
         '''    if (!preserve_vertex_residency) {
      InvalidateVertexBufferResidency((index - XE_GPU_REG_SHADER_CONSTANT_FETCH_00_0) / 2);
    }'''),
        ('''      uint64_t vertex_masks[2] = {};
      for (uint32_t i = 0; i < num_registers; ++i) {
        const uint32_t value = rex::byte_swap(base[i]);
        if (destination[i] == value) {''', '''      uint64_t vertex_masks[2] = {};
      const bool preserve_vertex_residency = shared_memory_ && shared_memory_->VertexResidencyEnabled();
      for (uint32_t i = 0; i < num_registers; ++i) {
        const uint32_t value = rex::byte_swap(base[i]);
        const uint32_t changed = destination[i] ^ value;
        if (!changed) {'''),
        ('''        const uint32_t vertex_slot = fetch_dword / 2;
        vertex_masks[vertex_slot >> 6] |= uint64_t(1) << (vertex_slot & 63);''', '''        if (!preserve_vertex_residency || !(fetch_dword & 1) || (changed & kVertexFetchSizeMask)) {
          const uint32_t vertex_slot = fetch_dword / 2;
          vertex_masks[vertex_slot >> 6] |= uint64_t(1) << (vertex_slot & 63);
        }'''),
    ]
    for old, new in edits:
        text = once(text, old, new)
    return text


def prepare_live_geometry(source):
    processor = source / 'src/graphics/d3d12/command_processor.cpp'
    text = processor.read_text(encoding='utf-8')
    patched = patch_live_geometry_processor(text)
    if patched != text:
        processor.write_text(patched, encoding='utf-8', newline='\n')
    patch_file(source, 'include/rex/graphics/shared_memory.h',
               'bool VertexResidencyEnabled() const', [
        ('  void SetVertexResidencyEnabled(bool enabled)',
         '''  bool VertexResidencyEnabled() const { return vertex_residency_enabled_; }
  void SetVertexResidencyEnabled(bool enabled)'''),
    ])
    patch_file(source, 'include/rex/graphics/d3d12/shared_memory.h',
               'using SharedMemory::VertexResidencyEnabled;', [
        ('  using SharedMemory::NativeIndexedPrimitivesEnabled;',
         '''  using SharedMemory::NativeIndexedPrimitivesEnabled;
  using SharedMemory::VertexResidencyEnabled;'''),
    ])
    patch_file(source, 'src/graphics/shared_memory.cpp',
               'const bool geometry_consumer', [
        ('''    const bool use_vertex_residency = source == UploadSource::kVertex &&
                                      vertex_residency_enabled_ && !watched_vertex_uploads_.empty();''',
         '''    // Guest index fetches can use the same watched guest bytes without
    // changing the residency policy for textures, resolves or shader exports.
    const bool geometry_consumer = source == UploadSource::kVertex || source == UploadSource::kIndex;
    const bool use_vertex_residency = geometry_consumer && vertex_residency_enabled_ &&
                                      !watched_vertex_uploads_.empty();'''),
    ])
