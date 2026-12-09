#include "parallel_animation.h"

#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))
#include <rex/cvar.h>
#include <simde/x86/sse2.h>
#include <windows.h>
#pragma comment(lib, "Synchronization.lib")

#include <algorithm>
#include <atomic>
#include <bit>
#include <memory>
#include <mutex>
#include <new>
#include <system_error>
#include <thread>
#include <vector>

REXCVAR_DEFINE_BOOL(ch2k8_parallel_animation, true, "CH2K8/Performance",
                    "Run independent animation groups on native workers")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

namespace {

constexpr uint32_t kVirtualRamEnd = 0x7F000000;
constexpr uint32_t kHostFlushBits = 0x8040;
constexpr uint32_t kHostExceptionsMasked = 0x1F80;
constexpr size_t kMinimumBatchBytes = 512 * 1024;

unsigned AdditionalWorkers() {
  DWORD_PTR affinity, system;
  unsigned cores = std::thread::hardware_concurrency();
  if (GetProcessAffinityMask(GetCurrentProcess(), &affinity, &system)) {
    cores = std::popcount(affinity);
  }
  return cores > 1 ? std::min(cores - 1, 8u) : 0;
}

struct CheckedRegion {
  uintptr_t begin = 0;
  uintptr_t end = 0;

  bool Contains(uint8_t* base, uint32_t first, uint64_t last, bool writable) {
    if (first < 0x10000 || last > kVirtualRamEnd || first >= last) return false;
    const auto host_begin = reinterpret_cast<uintptr_t>(base + first);
    const auto host_end = reinterpret_cast<uintptr_t>(base + last);
    if (host_begin >= begin && host_end <= end) return true;
    MEMORY_BASIC_INFORMATION info{};
    if (VirtualQuery(reinterpret_cast<void*>(host_begin), &info, sizeof(info)) != sizeof(info) ||
        info.State != MEM_COMMIT || (info.Type != MEM_PRIVATE && info.Type != MEM_MAPPED) ||
        (info.Protect != PAGE_READWRITE && info.Protect != PAGE_WRITECOPY &&
         (writable || info.Protect != PAGE_READONLY))) return false;
    begin = reinterpret_cast<uintptr_t>(info.BaseAddress);
    end = begin + info.RegionSize;
    return host_end <= end;
  }
};

struct Batch {
  std::vector<Ch2k8AnimationJob>& jobs;
  uint8_t* base;
  Ch2k8AnimationBody body;
  uint32_t caller_csr;
  std::atomic<size_t> next{0};
  bool defer_overlaps = false;

  void Run() {
    if (defer_overlaps) RunGroups<true>();
    else RunGroups<false>();
  }

  template<bool DeferOverlaps>
  void RunGroups() {
    const auto previous_csr = simde_mm_getcsr();
    for (size_t i = next.fetch_add(1, std::memory_order_relaxed); i < jobs.size();
         i = next.fetch_add(1, std::memory_order_relaxed)) {
      if constexpr (DeferOverlaps) { if (jobs[i].deferred) continue; }
      simde_mm_setcsr(caller_csr);
      body(jobs[i], base);
      jobs[i].mxcsr = simde_mm_getcsr();
    }
    simde_mm_setcsr(previous_csr);
  }
};

class AnimationWorkers {
 public:
  ~AnimationWorkers() {
    stopping_ = true;
    generation_.fetch_add(1, std::memory_order_release);
    WakeByAddressAll(&generation_);
    for (auto& thread : threads_) thread.join();
  }

  bool Run(Batch& batch, unsigned additional) {
    std::unique_lock submit(submit_, std::try_to_lock);
    if (!submit.owns_lock()) return false;
    try {
      while (threads_.size() < additional) {
        const auto seen = generation_.load(std::memory_order_relaxed);
        threads_.emplace_back([this, seen] { Worker(seen); });
      }
    } catch (const std::system_error&) {
      if (threads_.empty()) return false;
    }
    remaining_.store(uint32_t(threads_.size()), std::memory_order_relaxed);
    batch_ = &batch;
    generation_.fetch_add(1, std::memory_order_release);
    WakeByAddressAll(&generation_);
    batch.Run();
    for (uint32_t pending = remaining_.load(std::memory_order_acquire); pending;
         pending = remaining_.load(std::memory_order_acquire)) {
      WaitOnAddress(&remaining_, &pending, sizeof(pending), INFINITE);
    }
    return true;
  }

 private:
  void Worker(uint32_t seen) {
    for (;;) {
      const auto next = generation_.load(std::memory_order_acquire);
      if (next == seen) {
        WaitOnAddress(&generation_, &seen, sizeof(seen), INFINITE);
        continue;
      }
      seen = next;
      if (stopping_.load(std::memory_order_acquire)) return;
      batch_->Run();
      if (remaining_.fetch_sub(1, std::memory_order_acq_rel) == 1) {
        WakeByAddressSingle(&remaining_);
      }
    }
  }

  static_assert(std::atomic<uint32_t>::is_always_lock_free);
  std::mutex submit_;
  std::vector<std::thread> threads_;
  Batch* batch_ = nullptr;
  std::atomic<uint32_t> remaining_{0};
  std::atomic<uint32_t> generation_{0};
  std::atomic<bool> stopping_{false};
};

AnimationWorkers& SharedAnimationWorkers() {
  static AnimationWorkers pool;
  return pool;
}

std::unique_ptr<simde__m128i[]>& AnimationScratch(size_t bytes) {
  static thread_local std::unique_ptr<simde__m128i[]> storage;
  static thread_local size_t capacity = 0;
  if (bytes > capacity) {
    storage = std::make_unique_for_overwrite<simde__m128i[]>(bytes / 16);
    capacity = bytes;
  }
  return storage;
}

[[clang::noinline]] bool RunOverlappingAnimationGroups(
    PPCContext& context, uint8_t* base, Ch2k8AnimationBody body, Ch2k8AnimationMerge merge,
    std::vector<Ch2k8AnimationJob>& jobs, size_t scratch_bytes, unsigned workers, uint32_t mxcsr) {
  // An overlapping group reads results from earlier groups. Keep it on
  // the caller and replay it at the original point in the writeback order.
  size_t parallel_bytes = 0;
  for (size_t i = 0; i < jobs.size(); ++i) {
    auto& current = jobs[i];
    for (size_t j = 0; j < i; ++j) {
      const auto& previous = jobs[j];
      if (previous.staged_begin < current.staged_end && current.staged_begin < previous.staged_end) {
        current.deferred = true;
        break;
      }
    }
    if (!current.deferred) parallel_bytes += current.staged_end - current.staged_begin;
  }
  if (parallel_bytes < kMinimumBatchBytes) return false;
  auto& scratch = AnimationScratch(scratch_bytes);
  auto initialize_padding = [base](const Ch2k8AnimationJob& job) {
    const size_t prefix = job.output_begin - job.staged_begin;
    const size_t offset = job.output_end - job.staged_begin;
    const size_t suffix = job.staged_end - job.output_end;
    std::memcpy(job.staged, base + job.staged_begin, prefix);
    std::memcpy(job.staged + offset, base + job.output_end, suffix);
  };
  auto* cursor = reinterpret_cast<uint8_t*>(scratch.get());
  for (auto& job : jobs) {
    job.staged = cursor;
    if (!job.deferred) initialize_padding(job);
    cursor += job.staged_end - job.staged_begin;
  }

  Batch batch{jobs, base, body, mxcsr};
  batch.defer_overlaps = true;
  const auto fanout = std::min<unsigned>(workers, unsigned(parallel_bytes / 24576));
  if (!SharedAnimationWorkers().Run(batch, fanout)) return false;

  auto valid = [base](const Ch2k8AnimationJob& job) {
    // Both guest FTZ transitions must occur so the last scalar FP operation
    // supplies the original flags, independent of the worker's prior state.
    if (job.context.r11.u32 != job.input_end || !job.saw_vector_flush ||
        !job.saw_scalar_flush || (job.mxcsr & kHostFlushBits) || job.invalid_write) return false;
    const size_t prefix = job.output_begin - job.staged_begin;
    const size_t offset = job.output_end - job.staged_begin;
    const size_t suffix = job.staged_end - job.output_end;
    return !std::memcmp(job.staged, base + job.staged_begin, prefix) &&
           !std::memcmp(job.staged + offset, base + job.output_end, suffix);
  };
  for (const auto& job : jobs) {
    if (!job.deferred && !valid(job)) return false;
  }

  auto writeback_csr = mxcsr;
  int32_t remaining = int32_t(jobs.size());
  for (auto& job : jobs) {
    if (job.deferred) {
      job.context = context;
      initialize_padding(job);
      simde_mm_setcsr(writeback_csr);
      body(job, base);
      job.mxcsr = simde_mm_getcsr();
      if (!valid(job)) {
        context.r19.u64 = uint32_t(remaining);
        context.cr6.compare<int32_t>(remaining, 0, context.xer);
        simde_mm_setcsr(writeback_csr);
        return false;
      }
    }
    std::memcpy(base + job.output_begin, job.staged + job.output_begin - job.staged_begin,
                job.output_end - job.output_begin);
    merge(context, job);
    writeback_csr = job.mxcsr;
    --remaining;
  }
  context.r19.u64 = 0;
  context.cr6.compare<int32_t>(0, 0, context.xer);
  simde_mm_setcsr(writeback_csr);
  return true;
}

}  // namespace

bool Ch2k8ParallelAnimationGroups(PPCContext& context, uint8_t* base, Ch2k8AnimationBody body,
                                  Ch2k8AnimationMerge merge) {
  const int32_t groups = context.r19.s32;
  if (groups < 4 || groups > 512 || context.r19.u64 != uint32_t(groups) ||
      !REXCVAR_GET(ch2k8_parallel_animation)) return false;
  const uint32_t input_start = context.r11.u32;
  if (input_start < 0x10000 || input_start > kVirtualRamEnd - 16 || (input_start & 3)) return false;
  uint16_t first_count;
  std::memcpy(&first_count, base + input_start, sizeof(first_count));
  if (uint64_t(__builtin_bswap16(first_count)) * groups * 12 < kMinimumBatchBytes) return false;
  const unsigned workers = AdditionalWorkers();
  const uint32_t mxcsr = simde_mm_getcsr();
  if (!workers || (mxcsr & (kHostFlushBits | kHostExceptionsMasked)) != kHostExceptionsMasked ||
      (context.fpscr.csr & kHostFlushBits)) return false;

  try {
    // Parse the complete stream before scheduling. The original loop advances
    // past a BE count/start header and count XYZ triples for each group.
    CheckedRegion input, output;
    uint32_t stream = input_start;
    size_t scratch_bytes = 0;
    std::vector<Ch2k8AnimationJob> jobs;
    jobs.reserve(groups);
    for (int32_t i = 0; i < groups; ++i) {
      if (!input.Contains(base, stream & ~15u, uint64_t(stream) + 4, false)) return false;
      uint32_t header;
      std::memcpy(&header, base + stream, sizeof(header));
      header = __builtin_bswap32(header);
      const uint32_t bytes = (header >> 16) * 12;
      if (bytes < 64) return false;
      const uint64_t end = uint64_t(stream) + 4 + bytes;
      const uint64_t first = uint64_t(context.r20.u32) + (header & 0xFFFF) * 12;
      const uint64_t last = first + bytes;
      if (last > kVirtualRamEnd - 16 || end > kVirtualRamEnd - 16 || (first & 3)) return false;
      const auto aligned_first = uint32_t(first) & ~15u;
      const auto aligned_last = uint32_t(last + 15) & ~15u;
      if (!input.Contains(base, stream & ~15u, (end + 15) & ~uint64_t(15), false) ||
          !output.Contains(base, aligned_first, aligned_last, true)) return false;
      auto& job = jobs.emplace_back();
      job.context = context;
      job.context.r11.u64 = stream;
      job.input_end = uint32_t(end);
      job.output_begin = uint32_t(first);
      job.output_end = uint32_t(last);
      job.staged_begin = aligned_first;
      job.staged_end = aligned_last;
      scratch_bytes += aligned_last - aligned_first;
      if (scratch_bytes > 4 * 1024 * 1024) return false;
      stream = uint32_t(end);
    }
    if (scratch_bytes < kMinimumBatchBytes) return false;

    std::vector<const Ch2k8AnimationJob*> ordered;
    ordered.reserve(jobs.size());
    for (const auto& job : jobs) {
      if (job.staged_begin < ((stream + 15) & ~15u) &&
          (input_start & ~15u) < job.staged_end) return false;
      ordered.push_back(&job);
    }
    std::sort(ordered.begin(), ordered.end(), [](auto* lhs, auto* rhs) {
      return lhs->staged_begin < rhs->staged_begin;
    });
    for (size_t i = 1; i < ordered.size(); ++i) {
      if (ordered[i - 1]->staged_end > ordered[i]->staged_begin) {
        return RunOverlappingAnimationGroups(context, base, body, merge, jobs,
                                             scratch_bytes, workers, mxcsr);
      }
    }
    // Keep a per-caller staging arena. The native group computes every
    // output byte from guest RAM, so only the untouched alignment padding
    // needs initialization.
    auto& scratch = AnimationScratch(scratch_bytes);
    auto* cursor = reinterpret_cast<uint8_t*>(scratch.get());
    for (auto& job : jobs) {
      job.staged = cursor;
      const size_t prefix = job.output_begin - job.staged_begin;
      const size_t offset = job.output_end - job.staged_begin;
      const size_t size = job.staged_end - job.staged_begin;
      std::memcpy(cursor, base + job.staged_begin, prefix);
      std::memcpy(cursor + offset, base + job.output_end, size - offset);
      cursor += size;
    }

    Batch batch{jobs, base, body, mxcsr};
    const auto fanout = std::min<unsigned>(workers, unsigned(scratch_bytes / 24576));
    if (!SharedAnimationWorkers().Run(batch, fanout)) return false;
    for (const auto& job : jobs) {
      // Both guest FTZ transitions must occur. Each run then enters and leaves
      // with scalar FP mode, and the last run supplies the original final CSR.
      if (job.context.r11.u32 != job.input_end || !job.saw_vector_flush ||
          !job.saw_scalar_flush || (job.mxcsr & kHostFlushBits) || job.invalid_write) return false;
      const size_t prefix = job.output_begin - job.staged_begin;
      const size_t offset = job.output_end - job.staged_begin;
      const size_t suffix = job.staged_end - job.output_end;
      if (std::memcmp(job.staged, base + job.staged_begin, prefix) ||
          std::memcmp(job.staged + offset, base + job.output_end, suffix)) return false;
    }
    // Publish in guest order only after all jobs completed and passed the
    // stream and FP checks. The surrounding guest code still signals completion.
    for (const auto& job : jobs) {
      std::memcpy(base + job.output_begin, job.staged + job.output_begin - job.staged_begin,
                  job.output_end - job.output_begin);
      merge(context, job);
    }
    context.r19.u64 = 0;
    context.cr6.compare<int32_t>(0, 0, context.xer);
    simde_mm_setcsr(jobs.back().mxcsr);
    return true;
  } catch (const std::bad_alloc&) {
    return false;
  }
}

#else

bool Ch2k8ParallelAnimationGroups(PPCContext&, uint8_t*, Ch2k8AnimationBody, Ch2k8AnimationMerge) {
  return false;
}

#endif
