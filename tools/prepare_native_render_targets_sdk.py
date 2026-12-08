"""Install CH2K8's opt-in D3D12 render-target specialization in the pinned SDK."""
import subprocess
from pathlib import Path

from prepare_native_gpu_sdk import replace_once

ROOT = Path(__file__).resolve().parents[1]
COMMON = "src/graphics/pipeline/render_target/cache.cpp"
HEADER = "include/rex/graphics/pipeline/render_target/cache.h"
D3D12 = "src/graphics/d3d12/render_target_cache.cpp"
D3D12_HEADER = "include/rex/graphics/d3d12/render_target_cache.h"
MARKER = "// CH2K8 repeated RTV update v1"


def patch_header(text):
    text = replace_once(text, "#include <rex/assert.h>",
                        f"#include <rex/assert.h>\n{MARKER}\n"
                        "#include <rex/graphics/native_render_targets.h>")
    text = replace_once(text, "  const RegisterFile& register_file() const",
                        """  bool UpdateRenderTargets(bool is_rasterization_done,
                           reg::RB_DEPTHCONTROL normalized_depth_control,
                           uint32_t normalized_color_mask, const Shader& vertex_shader,
                           ch2k8::RenderTargetMode mode,
                           ch2k8::RenderTargetUpdateSample* sample);
  ch2k8::RenderTargetUpdateStats& render_target_update_stats() { return repeated_draw_stats_; }

  const RegisterFile& register_file() const""")
    return replace_once(text, "  DrawExtentEstimator draw_extent_estimator_;",
                        """  DrawExtentEstimator draw_extent_estimator_;

  // No resource pointers are retained by the specialization.
  using RepeatedDrawKey = std::array<uint32_t, 13>;
  RepeatedDrawKey repeated_draw_key_{};
  bool repeated_draw_valid_ = false;
  bool repeated_draw_clamp_ = false;
  bool repeated_draw_failed_ = false;
  bool repeated_draw_ownership_changed_ = false;
  ch2k8::RenderTargetUpdateStats repeated_draw_stats_;""")


def patch_common(text):
    site = "  const RegisterFile& regs = register_file();\n  bool interlock_barrier_only"
    text = replace_once(text, site, f"""  return UpdateRenderTargets(is_rasterization_done, normalized_depth_control,
                             normalized_color_mask, vertex_shader,
                             ch2k8::RenderTargetMode::kOff, nullptr);
}}

{MARKER}
bool RenderTargetCache::UpdateRenderTargets(
    bool is_rasterization_done, reg::RB_DEPTHCONTROL normalized_depth_control,
    uint32_t normalized_color_mask, const Shader& vertex_shader, ch2k8::RenderTargetMode mode,
    ch2k8::RenderTargetUpdateSample* sample) {{
  const RegisterFile& regs = register_file();
  bool interlock_barrier_only""")
    site = """  xenos::MsaaSamples msaa_samples = rb_surface_info.msaa_samples;
  assert_true"""
    text = replace_once(text, site, """  xenos::MsaaSamples msaa_samples = rb_surface_info.msaa_samples;
  const bool eligible = mode != ch2k8::RenderTargetMode::kOff && !interlock_barrier_only &&
                        is_rasterization_done && rb_surface_info.surface_pitch &&
                        msaa_samples == xenos::MsaaSamples::k1X &&
                        (normalized_color_mask & 0xF) && !(normalized_color_mask & ~0xFu) &&
                        !regs.Get<reg::PA_CL_CLIP_CNTL>().clip_disable;
  const bool clamp = REXCVAR_GET(mrt_edram_used_range_clamp_to_min);
  RepeatedDrawKey draw_key;
  bool verify_repeat = false;
  RenderTarget* expected_used[1 + xenos::kMaxColorRenderTargets];
  RenderTarget* expected_accumulated[1 + xenos::kMaxColorRenderTargets];
  if (eligible) {
    const bool uses_depth = normalized_depth_control.z_enable ||
                            normalized_depth_control.stencil_enable;
    // The clipped extent estimator reads only these scissor and viewport
    // registers. Unclipped draws may depend on vertex data in guest memory.
    draw_key = {
        regs[reg::RB_SURFACE_INFO::register_index],
        regs[reg::RB_COLOR_INFO::rt_register_indices[0]],
        uses_depth ? regs[reg::RB_DEPTH_INFO::register_index] : 0,
        uint32_t(uses_depth),
        regs[reg::PA_SC_WINDOW_OFFSET::register_index],
        regs[reg::PA_SC_WINDOW_SCISSOR_BR::register_index],
        regs[reg::PA_SC_WINDOW_SCISSOR_TL::register_index],
        regs[reg::PA_SC_SCREEN_SCISSOR_BR::register_index],
        regs[reg::PA_CL_VTE_CNTL::register_index],
        regs[reg::PA_SU_SC_MODE_CNTL::register_index],
        regs[reg::PA_SU_VTX_CNTL::register_index],
        regs[XE_GPU_REG_PA_CL_VPORT_YOFFSET],
        regs[XE_GPU_REG_PA_CL_VPORT_YSCALE],
    };
    // The range clamp can change the EDRAM coverage without a register write.
    const bool repeat = repeated_draw_valid_ && are_accumulated_render_targets_valid_ &&
                        draw_key == repeated_draw_key_ && clamp == repeated_draw_clamp_;
    if (sample) {
      sample->RecordCandidate(repeat);
    }
    if (repeat) {
      if (mode == ch2k8::RenderTargetMode::kReuse) {
        for (auto& transfers : last_update_transfers_) {
          transfers.clear();
        }
        return true;
      }
      verify_repeat = true;
      std::copy_n(last_update_used_render_targets_, 1 + xenos::kMaxColorRenderTargets,
                  expected_used);
      std::copy_n(last_update_accumulated_render_targets_, 1 + xenos::kMaxColorRenderTargets,
                  expected_accumulated);
    }
  }

  // Every generic update can change the outputs, even if it touches no tiles.
  repeated_draw_valid_ = false;
  repeated_draw_ownership_changed_ = false;
  assert_true""")
    site = """  return true;
}

uint32_t RenderTargetCache::GetLastUpdateBoundRenderTargets"""
    text = replace_once(text, site, """  if (verify_repeat &&
      (repeated_draw_ownership_changed_ ||
       !std::equal(std::begin(expected_used), std::end(expected_used),
                   last_update_used_render_targets_) ||
       !std::equal(std::begin(expected_accumulated), std::end(expected_accumulated),
                   last_update_accumulated_render_targets_) ||
       std::any_of(std::begin(last_update_transfers_), std::end(last_update_transfers_),
                   [](const auto& transfers) { return !transfers.empty(); }))) {
    REXGPU_ERROR("CH2K8 RTV repeat mismatch. Replayed the original target update.");
    // Continue with the authoritative result and disable repeats for this cache.
    repeated_draw_failed_ = true;
  }
  if (eligible && !repeated_draw_failed_) {
    repeated_draw_key_ = draw_key;
    repeated_draw_clamp_ = clamp;
    repeated_draw_valid_ = true;
  }
  return true;
}

uint32_t RenderTargetCache::GetLastUpdateBoundRenderTargets""")
    for signature in ("void RenderTargetCache::DestroyAllRenderTargets(bool shutting_down) {",
                      "void RenderTargetCache::ClearCache() {",
                      "void RenderTargetCache::PixelShaderInterlockFullEdramBarrierPlaced() {"):
        text = replace_once(text, signature, signature + "\n  repeated_draw_valid_ = false;")
    text = replace_once(text, "      // Claim the current range.\n      it->second.render_target = dest;",
                        "      // Claim the current range.\n"
                        "      repeated_draw_ownership_changed_ = true;\n"
                        "      it->second.render_target = dest;")
    text = replace_once(text, "  uint32_t dest_pitch_tiles = dest.GetPitchTiles();",
                        "  repeated_draw_valid_ = false;\n"
                        "  uint32_t dest_pitch_tiles = dest.GetPitchTiles();")
    # Snapshot the clamp state once, and use that same state in the reference path.
    return replace_once(text, "if (REXCVAR_GET(mrt_edram_used_range_clamp_to_min) &&",
                        "if (clamp &&")


def patch_d3d12_v1(text):
    site = "namespace rex::graphics::d3d12 {"
    text = replace_once(text, site, f"""{MARKER}
REXCVAR_DEFINE_BOOL(ch2k8_repeat_render_targets, false, "CH2K8/Graphics",
                    "Reuse repeated single-color D3D12 RTV updates");
REXCVAR_DEFINE_BOOL(ch2k8_verify_render_targets, false, "CH2K8/Graphics",
                    "Check repeated RTV updates against ReXGlue without skipping work");
REXCVAR_DEFINE_BOOL(ch2k8_skip_empty_render_target_transfers, false, "CH2K8/Graphics",
                    "Bypass D3D12 RTV transfer preparation when there is no transfer");
REXCVAR_DEFINE_BOOL(ch2k8_render_target_stats, false, "CH2K8/Graphics",
                    "Sample CPU time spent preparing D3D12 RTV state");

{site}""")
    text = replace_once(text, """  if (!RenderTargetCache::Update(is_rasterization_done, normalized_depth_control,
                                 normalized_color_mask, vertex_shader)) {""",
                        """  const bool host_targets = GetPath() == Path::kHostRenderTargets;
  auto mode = ch2k8::RenderTargetMode::kOff;
  if (host_targets) {
    if (REXCVAR_GET(ch2k8_verify_render_targets)) {
      mode = ch2k8::RenderTargetMode::kVerify;
    } else if (REXCVAR_GET(ch2k8_repeat_render_targets)) {
      mode = ch2k8::RenderTargetMode::kReuse;
    }
  }
  ch2k8::RenderTargetUpdateSample sample(host_targets && REXCVAR_GET(ch2k8_render_target_stats)
                                            ? &render_target_update_stats()
                                            : nullptr);
  const bool updated = UpdateRenderTargets(is_rasterization_done, normalized_depth_control,
                                          normalized_color_mask, vertex_shader, mode, &sample);
  sample.EndCommonUpdate();
  if (!updated) {""")
    return replace_once(text, """      PerformTransfersAndResolveClears(1 + xenos::kMaxColorRenderTargets,
                                       depth_and_color_render_targets, last_update_transfers());""",
                        """      const auto* transfers = last_update_transfers();
      constexpr uint32_t kTargetCount = 1 + xenos::kMaxColorRenderTargets;
      if (REXCVAR_GET(ch2k8_skip_empty_render_target_transfers) &&
          std::all_of(transfers, transfers + kTargetCount,
                      [](const auto& target_transfers) { return target_transfers.empty(); })) {
        // The draw path supplies no clear. An empty transfer list only resets scratch descriptors.
        current_temporary_descriptors_cpu_.clear();
        current_temporary_descriptors_gpu_.clear();
        sample.RecordSkippedTransferPass();
      } else {
        PerformTransfersAndResolveClears(kTargetCount, depth_and_color_render_targets, transfers);
      }""")


def patch_d3d12(text):
    text = patch_d3d12_v1(text)
    text = replace_once(text, '#include <array>', '#include <array>\n#include <chrono>')
    text = replace_once(text, 'REXCVAR_DEFINE_BOOL(ch2k8_render_target_stats,',
        '''REXCVAR_DEFINE_BOOL(ch2k8_compare_empty_render_target_transfers, false, "CH2K8/Graphics",
                    "Compare empty RTV transfer preparation paths within the same workload");
REXCVAR_DEFINE_BOOL(ch2k8_render_target_stats,''')
    text = replace_once(text, '''      if (REXCVAR_GET(ch2k8_skip_empty_render_target_transfers) &&
          std::all_of(transfers, transfers + kTargetCount,
                      [](const auto& target_transfers) { return target_transfers.empty(); })) {''',
        '''      const bool compare = REXCVAR_GET(ch2k8_compare_empty_render_target_transfers);
      const bool skip = !compare && REXCVAR_GET(ch2k8_skip_empty_render_target_transfers);
      const bool empty = (compare || skip) && std::all_of(
          transfers, transfers + kTargetCount,
          [](const auto& target_transfers) { return target_transfers.empty(); });
      // Random assignment avoids aligning a path with periodic draw states.
      static thread_local uint64_t eligible = 0;
      static thread_local uint32_t random = 0x6D2B79F5;
      static thread_local uint64_t counts[2]{}, times[2]{};
      const bool timed = compare && empty && ++eligible % 31 == 0;
      if (timed) {
        random ^= random << 13;
        random ^= random >> 17;
        random ^= random << 5;
      }
      const bool bypass = empty && (skip || (timed && (random & 1)));
      using Clock = std::chrono::steady_clock;
      const auto started = timed ? Clock::now() : Clock::time_point{};
      if (bypass) {''')
    return replace_once(text, '      SetCommandListRenderTargets(depth_and_color_render_targets);',
        '''      if (timed) {
        times[bypass] += std::chrono::duration_cast<std::chrono::nanoseconds>(
            Clock::now() - started).count();
        ++counts[bypass];
        if ((counts[0] + counts[1]) % 4096 == 0) {
          REXGPU_INFO("CH2K8 empty RTV transfer A/B: reference_samples={} reference_ns={} "
                      "bypass_samples={} bypass_ns={}", counts[0], times[0], counts[1], times[1]);
        }
      }
      SetCommandListRenderTargets(depth_and_color_render_targets);''')


def patch_gamma_resolve_header_v1(text):
    return replace_once(text, '  // Writes contents of host render targets within rectangles',
        '''  D3D12RenderTarget* GetNativeGammaResolveSource(
      const draw_util::ResolveInfo& resolve_info,
      const draw_util::ResolveCopyShaderConstants& constants);
  ID3D12PipelineState* native_gamma_resolve_pipeline_ = nullptr;
  uint64_t native_gamma_resolve_count_ = 0;

  // Writes contents of host render targets within rectangles''')


def patch_gamma_resolve_v1(text):
    text = replace_once(text, '#include "thirdparty/dxbc/DXBCChecksum.h"',
        '''#include "thirdparty/dxbc/DXBCChecksum.h"
#include <rex/graphics/native_gamma_resolve.dxbc.h>''')
    text = replace_once(text, 'namespace rex::graphics::d3d12 {',
        '''REXCVAR_DEFINE_BOOL(ch2k8_native_gamma_resolve, false, "CH2K8/Graphics",
                    "Resolve matching 1280x720 gamma render targets directly to guest memory")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

namespace rex::graphics::d3d12 {''')
    text = replace_once(text, '  // Create the resolve copying pipelines.',
        '''  if (!draw_resolution_scaled && REXCVAR_GET(ch2k8_native_gamma_resolve) &&
      GetPath() == Path::kHostRenderTargets) {
    native_gamma_resolve_pipeline_ = ui::d3d12::util::CreateComputePipeline(
        device, ch2k8::kNativeGammaResolveShader, sizeof(ch2k8::kNativeGammaResolveShader),
        resolve_copy_root_signature_);
    if (native_gamma_resolve_pipeline_) {
      native_gamma_resolve_pipeline_->SetName(L"CH2K8 direct gamma resolve");
    } else {
      REXGPU_WARN("CH2K8 direct gamma resolve pipeline unavailable");
    }
  }

  // Create the resolve copying pipelines.''')
    text = replace_once(text, '  dump_pipelines_.clear();',
        '''  dump_pipelines_.clear();
  ui::d3d12::util::ReleaseAndNull(native_gamma_resolve_pipeline_);
  native_gamma_resolve_count_ = 0;''')
    text = replace_once(text, 'bool D3D12RenderTargetCache::Resolve(const memory::Memory& memory,',
        '''D3D12RenderTargetCache::D3D12RenderTarget* D3D12RenderTargetCache::GetNativeGammaResolveSource(
    const draw_util::ResolveInfo& resolve_info,
    const draw_util::ResolveCopyShaderConstants& constants) {
  const auto& geometry = constants.dest_relative;
  if (geometry.edram_info.packed != 0x01000010 ||  // gamma, 1x, base 0, pitch 16
      geometry.coordinate_info.packed != 0x00091400 ||  // unscaled 1280 pixels, no offset
      geometry.dest_info.value != 0x01000302 ||  // 32-bit 2D, R/B exchange, 8-in-32 endian
      geometry.dest_coordinate_info.packed != 0x00005C28 ||
      resolve_info.height_div_8 != 90 || (constants.dest_base & 4095) ||
      constants.dest_base != resolve_info.copy_dest_extent_start) {
    return nullptr;
  }
  uint32_t base, width, rows, pitch;
  resolve_info.GetCopyEdramTileSpan(base, width, rows, pitch);
  if (base || width != 16 || rows != 45 || pitch != 16) return nullptr;
  GetResolveCopyRectanglesToDump(base, width, rows, pitch, dump_rectangles_);
  if (dump_rectangles_.size() != 1) return nullptr;
  const auto& rectangle = dump_rectangles_[0];
  if (!rectangle.render_target || rectangle.row_first || rectangle.rows != rows ||
      rectangle.row_first_start || rectangle.row_last_end != width) {
    return nullptr;
  }
  auto* source = static_cast<D3D12RenderTarget*>(rectangle.render_target);
  const auto key = source->key();
  if (key.base_tiles || key.GetPitchTiles() != pitch || key.is_depth ||
      key.msaa_samples != xenos::MsaaSamples::k1X ||
      key.GetColorFormat() != xenos::ColorRenderTargetFormat::k_8_8_8_8_GAMMA) {
    return nullptr;
  }
  const auto desc = source->resource()->GetDesc();
  return desc.Format == DXGI_FORMAT_R16G16B16A16_UNORM &&
                 desc.Width == 1280 && desc.Height >= 720 ? source : nullptr;
}

bool D3D12RenderTargetCache::Resolve(const memory::Memory& memory,''')
    text = replace_once(text, '''      bool direct_resolved = false;
      if (GetPath() == Path::kHostRenderTargets) {
        if (REXCVAR_GET(direct_host_resolve))''',
        '''      D3D12RenderTarget* gamma_source = nullptr;
      if (native_gamma_resolve_pipeline_ && !draw_resolution_scaled &&
          copy_shader == draw_util::ResolveCopyShaderIndex::kFast32bpp1x2xMSAA) {
        gamma_source = GetNativeGammaResolveSource(resolve_info, copy_shader_constants);
      }
      bool direct_resolved = false;
      if (GetPath() == Path::kHostRenderTargets && !gamma_source) {
        if (REXCVAR_GET(direct_host_resolve))''')
    text = replace_once(text, '''        if (command_processor_.RequestOneUseSingleViewDescriptors(
                bindless_resources_used_ ? uint32_t(draw_resolution_scaled) : 2, descriptors)) {''',
        '''        const uint32_t dest_element_log2 = gamma_source ? 2 : copy_shader_info.dest_bpe_log2;
        if (command_processor_.RequestOneUseSingleViewDescriptors(
                bindless_resources_used_ ? uint32_t(draw_resolution_scaled || gamma_source) : 2,
                descriptors)) {''')
    text = replace_once(text, '''                  copy_shader_info.dest_bpe_log2);
            }
            if (copy_shader_info.source_is_raw)''',
        '''                  dest_element_log2);
            }
            if (copy_shader_info.source_is_raw)''')
    text = replace_once(text, '''              shared_memory.WriteUintPow2UAVDescriptor(descriptor_dest.first,
                                                       copy_shader_info.dest_bpe_log2);''',
        '''              shared_memory.WriteUintPow2UAVDescriptor(descriptor_dest.first,
                                                       dest_element_log2);''')
    text = replace_once(text, '''          TransitionEdramBuffer(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);

          // Submit the resolve.''',
        '''          if (gamma_source) {
            descriptor_source = descriptors[bindless_resources_used_ ? 0 : 1];
            command_processor_.GetD3D12Provider().GetDevice()->CopyDescriptorsSimple(
                1, descriptor_source.first, gamma_source->descriptor_srv().GetHandle(),
                D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
            command_processor_.PushTransitionBarrier(
                gamma_source->resource(),
                gamma_source->SetResourceState(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE),
                D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
          } else {
            TransitionEdramBuffer(D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
          }

          // Submit the resolve.''')
    return replace_once(text, '''          command_processor_.SetExternalPipeline(resolve_copy_pipelines_[size_t(copy_shader)]);
          command_processor_.SubmitBarriers();
          command_list.D3DDispatch(copy_group_count_x, copy_group_count_y, 1);''',
        '''          command_processor_.SetExternalPipeline(gamma_source ? native_gamma_resolve_pipeline_
                                                               : resolve_copy_pipelines_[size_t(copy_shader)]);
          command_processor_.SubmitBarriers();
          if (gamma_source) {
            command_list.D3DDispatch(32, 45, 1);
            if ((++native_gamma_resolve_count_ - 1) % 256 == 0) {
              REXGPU_INFO("CH2K8 direct gamma resolves: {}", native_gamma_resolve_count_);
            }
          } else {
            command_list.D3DDispatch(copy_group_count_x, copy_group_count_y, 1);
          }''')


def patch_gamma_resolve_header(text):
    return replace_once(patch_gamma_resolve_header_v1(text),
        '  uint64_t native_gamma_resolve_count_ = 0;',
        '''  uint64_t native_gamma_resolve_count_ = 0;
  uint64_t native_gamma_compare_phase_ = UINT64_MAX;''')


def patch_gamma_resolve_v2(text):
    text = patch_gamma_resolve_v1(text)
    text = replace_once(text, 'REXCVAR_DEFINE_BOOL(ch2k8_native_gamma_resolve,',
        '''REXCVAR_DEFINE_BOOL(ch2k8_compare_gamma_resolve, false, "CH2K8/Graphics",
                    "Alternate stock and direct gamma resolves at D3D12 frame boundaries")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DEFINE_BOOL(ch2k8_native_gamma_resolve,''')
    text = replace_once(text, '  native_gamma_resolve_count_ = 0;',
        '  native_gamma_resolve_count_ = 0;\n  native_gamma_compare_phase_ = UINT64_MAX;')
    text = replace_once(text, '''        gamma_source = GetNativeGammaResolveSource(resolve_info, copy_shader_constants);
      }''', '''        gamma_source = GetNativeGammaResolveSource(resolve_info, copy_shader_constants);
        if (gamma_source && REXCVAR_GET(ch2k8_compare_gamma_resolve)) {
          const uint64_t frame = command_processor_.GetCurrentFrame();
          const uint64_t phase = frame / 120;
          if (phase != native_gamma_compare_phase_) {
            native_gamma_compare_phase_ = phase;
            REXGPU_INFO("CH2K8 gamma resolve phase: frame={} mode={}", frame,
                        (phase & 1) ? "direct" : "stock");
          }
          if (!(phase & 1)) gamma_source = nullptr;
        }
      }''')
    return text


def patch_gamma_resolve(text):
    text = patch_gamma_resolve_v2(text)
    text = replace_once(text, '''  if (!draw_resolution_scaled && REXCVAR_GET(ch2k8_native_gamma_resolve) &&
      GetPath() == Path::kHostRenderTargets) {''',
        '''  if (!draw_resolution_scaled && REXCVAR_GET(ch2k8_native_gamma_resolve) &&
      GetPath() == Path::kHostRenderTargets && REXCVAR_GET(gamma_render_target_as_unorm16)) {''')
    return replace_once(text, '''      constants.dest_base != resolve_info.copy_dest_extent_start) {''',
        '''      constants.dest_base != resolve_info.copy_dest_extent_start ||
      resolve_info.copy_dest_extent_length < 0x397800) {  // Last tiled word plus four bytes.
    // The fused dispatch writes a fixed rectangle. Require the guest memory
    // range reserved by the standard resolve to cover every store.''')


def prepare_native_render_targets(source):
    from prepare_native_assets_sdk import patch_d3d12_resolve_upload_source
    from prepare_native_sync_sdk import patch_render_target_header

    updated = {}
    for name, patch in ((HEADER, patch_header), (COMMON, patch_common),
                        (D3D12, patch_d3d12), (D3D12_HEADER, patch_gamma_resolve_header)):
        path = source / name
        pinned = subprocess.check_output(
            ["git", "-C", str(source), "show", f"HEAD:{name}"], encoding="utf-8")
        previous = (pinned, patch_render_target_header(pinned)) if name == HEADER else (pinned,)
        current = path.read_text(encoding="utf-8")
        for variant in previous:
            expected = patch(variant)
            if name == D3D12:
                from prepare_native_command_path_sdk import patch_native_targets
                final = patch_gamma_resolve(patch_d3d12_resolve_upload_source(expected))
                supported = (variant, expected, patch_d3d12_v1(variant),
                             patch_d3d12_resolve_upload_source(expected),
                             patch_gamma_resolve_v1(patch_d3d12_resolve_upload_source(expected)),
                             patch_gamma_resolve_v2(patch_d3d12_resolve_upload_source(expected)),
                             final, patch_native_targets(final))
            elif name == D3D12_HEADER:
                from prepare_native_command_path_sdk import patch_native_targets_header
                final = expected
                supported = (variant, patch_gamma_resolve_header_v1(variant), expected,
                             patch_native_targets_header(expected))
            else:
                final = expected
                supported = (variant, expected)
            if current in supported:
                if name == D3D12 and current == patch_native_targets(final):
                    final = current
                if name == D3D12_HEADER and current == patch_native_targets_header(final):
                    final = current
                updated[path] = final
                break
        else:
            raise ValueError(f"Unreviewed render-target SDK changes: {name}")
    for header in ("native_render_targets.h", "native_gamma_resolve.dxbc.h"):
        updated[source / "include/rex/graphics" / header] = (
            ROOT / "port/sdk_patches" / header).read_text(encoding="utf-8")
    for path, content in updated.items():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8", newline="\n")
