"""Measure D3D12 frame-end residency policies on the same game workload."""

from prepare_native_assets_sdk import once


def patch_page_refresh_comparison(text):
    return once(text, '''    if (REXCVAR_GET(clear_memory_page_state) && shared_memory_) {
      shared_memory_->SetSystemPageBlocksValidWithGpuDataWritten();
    }''', '''    if (shared_memory_) {
      shared_memory_->RefreshPageStateAtFrameEnd(frame_current_);
    }''')


def prepare_page_refresh_compare(source):
    header = source / 'include/rex/graphics/d3d12/shared_memory.h'
    implementation = source / 'src/graphics/d3d12/shared_memory.cpp'
    header_text = header.read_text(encoding='utf-8')
    text = implementation.read_text(encoding='utf-8')
    if 'RefreshPageStateAtFrameEnd(' not in header_text:
        header_text = once(header_text, '  void CompletedSubmissionUpdated();',
                           '''  void RefreshPageStateAtFrameEnd(uint64_t frame);
  void CompletedSubmissionUpdated();''')
        header_text = once(header_text, '  D3D12CommandProcessor& command_processor_;', '''  struct PageRefreshComparison {
    bool measuring = false;
    uint64_t thread_cpu_at_start = UINT64_MAX;
    uint64_t bytes = 0;
    uint64_t copies = 0;
    uint64_t vertex_bytes = 0;
    uint64_t vertex_copies = 0;
  } page_refresh_comparison_;

  D3D12CommandProcessor& command_processor_;''')
        header.write_text(header_text, encoding='utf-8', newline='\n')
    if 'REXCVAR_DEFINE_BOOL(ch2k8_compare_shared_page_refresh,' in text:
        return
    text = once(text, 'REXCVAR_DECLARE(bool, ch2k8_gpu_stats);', '''REXCVAR_DEFINE_BOOL(ch2k8_compare_shared_page_refresh, false, "GPU/CH2K8",
                    "Alternate residency refresh and retention during a D3D12 benchmark")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DECLARE(bool, clear_memory_page_state);
REXCVAR_DECLARE(bool, ch2k8_gpu_stats);''')
    text = once(text, 'void D3D12SharedMemory::CompletedSubmissionUpdated() {',
                '''namespace {
uint64_t PageRefreshThreadCpuTicks() {
  FILETIME created, exited, kernel, user;
  if (!GetThreadTimes(GetCurrentThread(), &created, &exited, &kernel, &user)) {
    return UINT64_MAX;
  }
  return (uint64_t(kernel.dwHighDateTime) << 32 | kernel.dwLowDateTime) +
         (uint64_t(user.dwHighDateTime) << 32 | user.dwLowDateTime);
}
}  // namespace

void D3D12SharedMemory::RefreshPageStateAtFrameEnd(uint64_t frame) {
  bool refresh = REXCVAR_GET(clear_memory_page_state);
  if (REXCVAR_GET(ch2k8_compare_shared_page_refresh)) {
    constexpr uint64_t kFramesPerPhase = 180;
    constexpr uint64_t kWarmupFrames = 60;
    const uint64_t phase = frame / kFramesPerPhase;
    const uint64_t phase_frame = frame % kFramesPerPhase;
    auto& comparison = page_refresh_comparison_;
    if (phase_frame + 1 == kWarmupFrames) {
      comparison = {};
      comparison.measuring = true;
      comparison.thread_cpu_at_start = PageRefreshThreadCpuTicks();
      REXGPU_INFO("CH2K8 page refresh phase start: phase={} frame={} mode={}", phase, frame + 1,
                  (phase & 1) == 0 ? "refresh" : "retain");
    }
    if (phase_frame + 1 == kFramesPerPhase && comparison.measuring) {
      const uint64_t current_ticks = PageRefreshThreadCpuTicks();
      const bool cpu_sample_valid = current_ticks != UINT64_MAX &&
                                    comparison.thread_cpu_at_start <= current_ticks;
      const uint64_t cpu_ticks = cpu_sample_valid ? current_ticks - comparison.thread_cpu_at_start : 0;
      REXGPU_INFO("CH2K8 page refresh phase end: phase={} frame={} bytes={} copies={} vertex_bytes={} "
                  "vertex_copies={} cpu_ticks={} cpu_sample_valid={}",
                  phase, frame + 1, comparison.bytes, comparison.copies, comparison.vertex_bytes,
                  comparison.vertex_copies, cpu_ticks, cpu_sample_valid);
      comparison.measuring = false;
    }
    refresh = ((frame + 1) / kFramesPerPhase & 1) == 0;
  }
  if (refresh) {
    SetSystemPageBlocksValidWithGpuDataWritten();
  }
}

void D3D12SharedMemory::CompletedSubmissionUpdated() {''')
    text = once(text, '''      if (count_uploads || compare_request) {
        bytes += upload_buffer_size;''',
                '''      if (page_refresh_comparison_.measuring) {
        auto& comparison = page_refresh_comparison_;
        comparison.bytes += upload_buffer_size;
        ++comparison.copies;
        if (current_upload_source_ == UploadSource::kVertex) {
          comparison.vertex_bytes += upload_buffer_size;
          ++comparison.vertex_copies;
        }
      }
      if (count_uploads || compare_request) {
        bytes += upload_buffer_size;''')
    implementation.write_text(text, encoding='utf-8', newline='\n')
