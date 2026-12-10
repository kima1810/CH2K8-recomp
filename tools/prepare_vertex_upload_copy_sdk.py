"""Experiment with streaming writes to D3D12 vertex upload heaps."""
from pathlib import Path

from prepare_native_assets_sdk import once


ROOT = Path(__file__).resolve().parents[1]
INCLUDE = '#include <rex/graphics/vertex_upload_copy.h>'


def patch_vertex_upload_submission(text):
    text = once(text, '#include <rex/logging.h>', '#include <rex/logging.h>\n' + INCLUDE)
    return once(text, '    direct_queue->ExecuteCommandLists(1, execute_command_lists);',
                '    ch2k8::FlushVertexUploadStores();\n'
                '    direct_queue->ExecuteCommandLists(1, execute_command_lists);')


def prepare_vertex_upload_copy(source):
    shared = source / 'src/graphics/d3d12/shared_memory.cpp'
    shared_text = shared.read_text(encoding='utf-8')
    if INCLUDE not in shared_text:
        shared_text = once(shared_text, '#include <rex/logging.h>', '#include <rex/logging.h>\n' + INCLUDE)
        shared_text = once(shared_text, 'REXCVAR_DECLARE(bool, ch2k8_gpu_stats);', '''REXCVAR_DEFINE_BOOL(ch2k8_stream_vertex_uploads, false, "GPU/CH2K8",
                    "Stream aligned vertex uploads into write-combined D3D12 memory")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_compare_vertex_upload_copy, false, "GPU/CH2K8",
                    "Alternate ordinary and streaming copies on D3D12 frame boundaries")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, ch2k8_gpu_stats);''')
        shared_text = once(shared_text, '''        std::memcpy(upload_buffer_mapping,
                    memory().TranslatePhysical(upload_range_start << page_size_log2()),
                    upload_buffer_size);''', '''        const auto* upload_source =
            memory().TranslatePhysical(upload_range_start << page_size_log2());
        if (current_upload_source_ == UploadSource::kVertex &&
            REXCVAR_GET(ch2k8_stream_vertex_uploads) &&
            ch2k8::CanStreamVertexUpload(upload_buffer_mapping, upload_buffer_size)) {
          const bool compare = REXCVAR_GET(ch2k8_compare_vertex_upload_copy);
          using Clock = std::chrono::steady_clock;
          struct CopyStats {
            uint64_t phase = UINT64_MAX, copies = 0, bytes = 0;
            uint64_t samples = 0, sampled_bytes = 0, sampled_ns = 0;
          };
          static thread_local CopyStats stats;
          static thread_local uint32_t random = 0x6D2B79F5;
          bool stream = true;
          bool measure = false;
          bool sample = false;
          if (compare) {
            constexpr uint64_t kFramesPerPhase = 180;
            constexpr uint64_t kWarmupFrames = 60;
            const uint64_t frame = command_processor_.GetCurrentFrame();
            const uint64_t phase = frame / kFramesPerPhase;
            stream = (phase & 1) != 0;
            if (stats.phase != phase) {
              if (stats.copies) {
                REXGPU_INFO("CH2K8 vertex upload phase end: phase={} frame={} copies={} "
                            "bytes={} samples={} sampled_ns={} sampled_bytes={}",
                            stats.phase, frame, stats.copies, stats.bytes,
                            stats.samples, stats.sampled_ns, stats.sampled_bytes);
              }
              stats = {};
              stats.phase = phase;
            }
            measure = frame % kFramesPerPhase >= kWarmupFrames;
            if (measure) {
              if (!stats.copies) {
                REXGPU_INFO("CH2K8 vertex upload phase start: phase={} frame={} mode={}",
                            phase, frame, stream ? "stream" : "baseline");
              }
              random ^= random << 13;
              random ^= random >> 17;
              random ^= random << 5;
              sample = (random & 31) == 0;
            }
          }
          const auto started = sample ? Clock::now() : Clock::time_point{};
          if (stream) {
            ch2k8::StreamVertexUpload(upload_buffer_mapping, upload_source, upload_buffer_size);
          } else {
            std::memcpy(upload_buffer_mapping, upload_source, upload_buffer_size);
          }
          if (sample) {
            stats.sampled_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(
                Clock::now() - started).count();
            stats.sampled_bytes += upload_buffer_size;
            ++stats.samples;
          }
          if (measure) {
            ++stats.copies;
            stats.bytes += upload_buffer_size;
          }
        } else {
          std::memcpy(upload_buffer_mapping, upload_source, upload_buffer_size);
        }''')
        shared.write_text(shared_text, encoding='utf-8', newline='\n')
    name = 'vertex_upload_copy.h'
    path = source / 'include/rex/graphics' / name
    contents = (ROOT / 'port/sdk_patches' / name).read_bytes()
    if not path.is_file() or path.read_bytes() != contents:
        path.write_bytes(contents)
