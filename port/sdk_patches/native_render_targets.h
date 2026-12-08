#pragma once

#include <array>
#include <chrono>
#include <cstdint>

#include <rex/logging.h>

namespace rex::graphics::ch2k8 {

enum class RenderTargetMode { kOff, kReuse, kVerify };

struct RenderTargetUpdateStats {
  uint64_t updates = 0;
  uint64_t eligible = 0;
  uint64_t repeated = 0;
  uint64_t empty_transfer_passes_skipped = 0;
  uint64_t samples = 0;
  uint64_t sampled_ns = 0;
  uint64_t total_sampled_ns = 0;
};

class RenderTargetUpdateSample {
 public:
  explicit RenderTargetUpdateSample(RenderTargetUpdateStats* stats) : stats_(stats) {
    if (stats_ && ++stats_->updates % 31 == 0) {
      start_ = Clock::now();
    }
  }

  void RecordCandidate(bool repeated) {
    if (stats_) {
      ++stats_->eligible;
      stats_->repeated += repeated;
    }
  }

  void EndCommonUpdate() {
    if (start_ != Clock::time_point{}) {
      stats_->sampled_ns += ElapsedNanoseconds();
    }
  }

  void RecordSkippedTransferPass() {
    if (stats_) {
      ++stats_->empty_transfer_passes_skipped;
    }
  }

  ~RenderTargetUpdateSample() {
    if (start_ != Clock::time_point{}) {
      ++stats_->samples;
      stats_->total_sampled_ns += ElapsedNanoseconds();
    }
    if (stats_ && stats_->updates % 32768 == 0) {
      REXGPU_INFO("CH2K8 RTV update: updates={} eligible={} repeated={} samples={} sampled_ns={} "
                  "total_sampled_ns={} empty_transfer_passes_skipped={}",
                  stats_->updates, stats_->eligible, stats_->repeated, stats_->samples,
                  stats_->sampled_ns, stats_->total_sampled_ns,
                  stats_->empty_transfer_passes_skipped);
    }
  }

 private:
  using Clock = std::chrono::steady_clock;
  uint64_t ElapsedNanoseconds() const {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start_).count();
  }

  RenderTargetUpdateStats* stats_;
  Clock::time_point start_{};
};

}  // namespace rex::graphics::ch2k8
