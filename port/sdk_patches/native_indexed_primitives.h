#pragma once

#include <rex/graphics/primitive_processor.h>
#include <rex/graphics/shared_memory.h>

namespace rex::graphics::d3d12 {

inline bool PrepareNativeIndexedPrimitive(const RegisterFile& regs,
                                          PrimitiveProcessor::ProcessingResult& result,
                                          bool allow_auto_index = false) {
  const auto draw = regs.Get<reg::VGT_DRAW_INITIATOR>();
  const auto type = draw.prim_type;
  const bool strip = type == xenos::PrimitiveType::kTriangleStrip ||
                     type == xenos::PrimitiveType::kLineStrip;
  if ((!strip && type != xenos::PrimitiveType::kTriangleList &&
       type != xenos::PrimitiveType::kLineList) ||
      !draw.num_indices ||
      (xenos::IsMajorModeExplicit(draw.major_mode, type) &&
       regs.Get<reg::VGT_OUTPUT_PATH_CNTL>().path_select == xenos::VGTOutputPath::kTessellationEnable)) {
    return false;
  }

  if (draw.source_select == xenos::SourceSelect::kAutoIndex && allow_auto_index) {
    result = {type, type, Shader::HostVertexShaderType::kVertex,
              regs.Get<reg::VGT_HOS_CNTL>().tess_mode, draw.num_indices, draw.num_indices,
              0, PrimitiveProcessor::ProcessedIndexBufferType::kNone, 0,
              xenos::IndexFormat::kInt16, xenos::Endian::kNone, false, SIZE_MAX};
    return true;
  }
  if (draw.source_select != xenos::SourceSelect::kDMA) {
    return false;
  }

  const auto dma = regs.Get<reg::VGT_DMA_SIZE>();
  const bool index_16bit = draw.index_size == xenos::IndexFormat::kInt16;
  if (draw.num_indices > dma.num_words ||
      (index_16bit && dma.swap_mode != xenos::Endian::kNone &&
       dma.swap_mode != xenos::Endian::k8in16)) {
    return false;
  }
  const uint32_t index_shift = index_16bit ? 1 : 2;
  const uint32_t base = regs[XE_GPU_REG_VGT_DMA_BASE] & ~((1u << index_shift) - 1);
  if (base > SharedMemory::kBufferSize ||
      (uint32_t(draw.num_indices) << index_shift) > SharedMemory::kBufferSize - base) {
    return false;
  }

  bool restart = false;
  if (strip && regs.Get<reg::PA_SU_SC_MODE_CNTL>().multi_prim_ib_ena) {
    if (!index_16bit) {
      return false;
    }
    const uint32_t restart_index =
        xenos::GpuSwap(regs.Get<reg::VGT_MULTI_PRIM_IB_RESET_INDX>().reset_indx, dma.swap_mode);
    // ReXGlue disables unrepresentable restart indices and may have to rewrite
    // any representable value other than the D3D12 strip-cut value.
    if (restart_index < UINT16_MAX) {
      return false;
    }
    restart = restart_index == UINT16_MAX;
  }

  result = {type, type, Shader::HostVertexShaderType::kVertex,
            regs.Get<reg::VGT_HOS_CNTL>().tess_mode, draw.num_indices, draw.num_indices,
            0, PrimitiveProcessor::ProcessedIndexBufferType::kGuestDMA, base,
            draw.index_size, dma.swap_mode, restart, SIZE_MAX};
  return true;
}

}  // namespace rex::graphics::d3d12
