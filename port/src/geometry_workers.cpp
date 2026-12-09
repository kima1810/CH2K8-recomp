#include "geometry_workers.h"

#include "generated/default/ch2k8_pch.h"
#include "native_worker_pool.h"

#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))

#include <rex/cvar.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

#include <array>
#include <chrono>
#include <cstring>

REXCVAR_DEFINE_BOOL(ch2k8_native_geometry_jobs, true, "CH2K8/Performance",
                    "Execute independent geometry jobs on native worker lanes")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(ch2k8_compare_native_geometry_jobs, false, "CH2K8/Diagnostics",
                    "Alternate native geometry lane counts during a single launch")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

REXCVAR_DEFINE_BOOL(ch2k8_compare_model_waves, false, "CH2K8/Diagnostics",
                    "Alternate model-aware geometry batching during a single launch")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

DECLARE_REX_FUNC(sub_84725580);
DECLARE_REX_FUNC(sub_847259D0);
DECLARE_REX_FUNC(sub_847259A0);
DECLARE_REX_FUNC(sub_84D5D578);

namespace {

using Clock = std::chrono::steady_clock;
const auto started = Clock::now();
constexpr unsigned kMaxJobs = 12;
constexpr unsigned kMaxLanes = 4;
constexpr uint32_t kStackSize = 64 * 1024;
constexpr uint32_t kUnverifiedPoseBytes = 256 * 1024;

unsigned LaneCount() {
  static const auto cores = Ch2k8WorkerPool::AvailableCores();
  return cores >= 32 ? 4 : cores >= 24 ? 3 : cores >= 6 ? 2 : 1;
}

unsigned ScopeWidth() {
  if (!REXCVAR_GET(ch2k8_compare_native_geometry_jobs)) return LaneCount();
  const auto maximum =
      Ch2k8WorkerPool::AvailableCores() >= 12 ? std::max(3u, LaneCount()) : LaneCount();
  const auto seconds =
      std::chrono::duration_cast<std::chrono::seconds>(Clock::now() - started).count();
  return unsigned((seconds / 6) % maximum) + 1;
}

struct Footprint {
  struct Range {
    uint32_t begin, size;
  };
  std::array<Range, 2> writes{};
  std::array<Range, 9> reads{};
  bool known = false;
};

uint32_t BackingAddress(uint32_t a) {
  if (a >= 0xA0000000u) {
    return 0xA0000000u + (a & 0x1FFFFFFFu) + (REX_PHYS_HOST_OFFSET(a));
  }
  if (a >= 0x90000000 && a < 0xA0000000) return a - 0x10000000;
  if (a >= 0x7F000000 && a < 0x80000000) return a + 0x21000000;
  return a;
}

constexpr size_t kModelSlots = 2048;
std::array<SRWLOCK, kModelSlots> model_slots{};
// Accessed only while holding the same model slot as the constructor.
std::array<uint32_t, kModelSlots> constructed_models{};

unsigned ModelSlot(uint32_t descriptor) {
  uint32_t word = BackingAddress(descriptor) >> 4;
  return ((word ^ (word >> 11)) * 0x9E3779B1u) >> 21;
}

class WaveLeases {
 public:
  bool Add(uint32_t descriptor) {
    const auto slot = ModelSlot(descriptor);
    if (!TryAcquireSRWLockExclusive(&model_slots[slot])) return false;
    slots_[count_++] = slot;
    return true;
  }

  void RemoveLast() { ReleaseSRWLockExclusive(&model_slots[slots_[--count_]]); }

  ~WaveLeases() {
    for (unsigned i = 0; i < count_; ++i) ReleaseSRWLockExclusive(&model_slots[slots_[i]]);
  }

 private:
  std::array<unsigned, kMaxJobs> slots_{};
  unsigned count_ = 0;
};

const uint8_t* Address(const uint8_t* base, uint32_t a) { return REX_RAW_ADDR(a); }

bool ContainsReadableRange(uint8_t* base, uint32_t a, uint32_t bytes) {
  if (a < 0x10000 || !bytes || uint64_t(a) + bytes > UINT32_MAX ||
      (a >> 28) != ((a + bytes - 1) >> 28))
    return false;
  const auto* start = Address(base, a);
  MEMORY_BASIC_INFORMATION region{};
  if (VirtualQuery(start, &region, sizeof(region)) != sizeof(region) ||
      region.State != MEM_COMMIT ||
      (region.Protect != PAGE_READONLY && region.Protect != PAGE_READWRITE &&
       region.Protect != PAGE_WRITECOPY))
    return false;
  return uintptr_t(start) + bytes <= uintptr_t(region.BaseAddress) + region.RegionSize;
}

uint32_t WordAt(uint8_t* base, uint32_t a) {
  uint32_t n;
  std::memcpy(&n, Address(base, a), sizeof(n));
  return __builtin_bswap32(n);
}

bool Overlap(Footprint::Range a, Footprint::Range b) {
  return a.size && b.size && a.begin < uint64_t(b.begin) + b.size &&
         b.begin < uint64_t(a.begin) + a.size;
}

uint32_t PoseReadSize(uint8_t* base, uint32_t pose, uint32_t descriptor, uint32_t control,
                      uint32_t matrices) {
  constexpr uint32_t kPackedPoseType = 0xE3000000;
  constexpr uint32_t kMatrixBytes = 48;
  const auto matrices_count = WordAt(base, pose + 4);
  if (WordAt(base, pose) != kPackedPoseType || (matrices & 15u) ||
      WordAt(base, pose + 8) != kMatrixBytes || matrices != pose + 16 ||
      !matrices_count || matrices_count > 1024 ||
      !ContainsReadableRange(base, matrices, matrices_count * kMatrixBytes))
    return kUnverifiedPoseBytes;

  const auto vertices = std::rotl(control, 24) & 0xFFFu;
  const auto indices = WordAt(base, descriptor + 20);
  const auto padded = (vertices + 7) & ~7u;
  if (padded && ((indices & 15u) || !ContainsReadableRange(base, indices, padded * 8)))
    return kUnverifiedPoseBytes;

  // The palette kernel reads three 10-bit matrix indices from the first
  // word of each eight-byte record, including records in the padded tail.
  for (uint32_t i = 0; i < padded; ++i) {
    const auto packed = WordAt(base, indices + i * 8);
    if (((packed >> 20) & 1023u) >= matrices_count ||
        ((packed >> 10) & 1023u) >= matrices_count ||
        (packed & 1023u) >= matrices_count)
      return kUnverifiedPoseBytes;
  }
  return matrices_count * kMatrixBytes;
}

Footprint DescribeFootprint(uint8_t* base, uint32_t node, bool exact_pose) {
  Footprint access;
  if (!ContainsReadableRange(base, node, 40) || WordAt(base, node + 36)) return access;
  const auto desc = WordAt(base, node + 4);
  if (constructed_models[ModelSlot(desc)] != BackingAddress(desc)) return access;
  const auto pose = WordAt(base, node + 8);
  const auto output = WordAt(base, node + 12);
  if ((desc & 15) || !ContainsReadableRange(base, desc, 176) ||
      !ContainsReadableRange(base, pose, 16))
    return access;
  const auto control = WordAt(base, desc);
  const auto layout = WordAt(base, desc + 8);
  // A cloned model's constructor places the mutable palette pair directly
  // after the descriptor and its optional, owned transform records.
  const auto palette_bytes = std::rotl(control, 15) & 0x7FF8u;
  const auto local_records =
      WordAt(base, desc + 24) == desc + 176 ? ((control >> 1) & 31u) * 12 : 0;
  const auto first_palette = desc + ((176 + local_records + 15) & ~15u);
  const auto first = WordAt(base, desc + 116);
  const auto last = WordAt(base, desc + 120);
  const auto palette = std::min(first, last);
  const auto distance = std::max(first, last) - palette;
  const auto vertices = layout >> 18;
  const auto output_size = (vertices * 24 + 15) & ~15u;
  if (!(layout & 1) || palette != first_palette || distance != palette_bytes || !distance ||
      (distance & 15) || vertices > 2048 ||
      !ContainsReadableRange(base, desc, (palette - desc) + 2 * distance) ||
      (output &&
       ((output & 15) || output_size == 0 || !ContainsReadableRange(base, output, output_size))))
    return access;
  access.writes[0] = {BackingAddress(desc), (palette - desc) + 2 * distance};
  access.writes[1] = {BackingAddress(output), output ? output_size : 0};
  if (Overlap(access.writes[0], access.writes[1])) return access;
  access.reads[0] = {BackingAddress(node), 40};
  access.reads[1] = {BackingAddress(pose), 32};
  const auto matrices = WordAt(base, pose + 12);
  const auto matrix_bytes =
      exact_pose ? PoseReadSize(base, pose, desc, control, matrices) : kUnverifiedPoseBytes;
  access.reads[2] = {BackingAddress(matrices), matrix_bytes};
  for (unsigned i = 0; i < 6; ++i) {
    const auto blob = WordAt(base, desc + 12 + 4 * i);
    if (blob) access.reads[i + 3] = {BackingAddress(blob) & ~15u, 48 * 1024};
  }
  access.known = true;
  return access;
}

bool Independent(const Footprint& a, const Footprint& b) {
  if (!a.known || !b.known) return false;
  for (const auto& out : a.writes) {
    for (const auto& other : b.writes)
      if (Overlap(out, other)) return false;
    for (const auto& in : b.reads)
      if (Overlap(out, in)) return false;
  }
  for (const auto& in : a.reads)
    for (const auto& out : b.writes)
      if (Overlap(in, out)) return false;
  return true;
}

struct Job {
  PPCContext final_context;
  Footprint access;
  uint32_t node = 0;
  uint32_t descriptor = 0;
  uint32_t pose = 0;
  uint32_t output = 0;
  uint32_t next = 0;
  uint32_t factor = 0;
  uint32_t mxcsr = 0;
};

struct ModelWork {
  uint32_t pose;
  uint32_t cost;
  unsigned first, last;
};

struct Wave {
  std::array<Job, kMaxJobs> jobs;
  std::array<ModelWork, kMaxJobs> models;
  std::array<unsigned, kMaxJobs> sibling;
  unsigned model_count = 0;
  PPCContext initial;
  std::atomic<unsigned> next{0};
  uint8_t* base = nullptr;
  unsigned length = 0;
  uint32_t stack_base = 0;
  uint32_t initial_csr = 0;
};

bool PrepareJob(uint8_t* base, uint32_t node, Job& job, bool exact_pose) {
  if ((node & 15) != 0) return false;
  auto access = DescribeFootprint(base, node, exact_pose);
  if (!access.known) return false;
  job.access = access;
  job.node = node;
  job.next = WordAt(base, node);
  job.descriptor = WordAt(base, node + 4);
  job.pose = WordAt(base, node + 8);
  job.output = WordAt(base, node + 12);
  job.factor = WordAt(base, node + 32);
  return node != job.next;
}

void BuildModels(Wave& wave, bool group) {
  wave.model_count = 0;
  for (unsigned i = 0; i < wave.length; ++i) {
    const auto& job = wave.jobs[i];
    const uint32_t pose = BackingAddress(job.pose);
    // The vertex span predicts mesh work. Palette bytes account for jobs
    // that produce model transforms with no vertex output.
    const auto cost = job.access.writes[1].size + job.access.writes[0].size;
    auto* end = wave.models.data() + wave.model_count;
    auto* model = end;
    if (group) {
      model = std::find_if(wave.models.data(), end, [pose](const ModelWork& candidate) {
        return candidate.pose == pose;
      });
    }
    wave.sibling[i] = kMaxJobs;
    if (model == end) {
      *model = {pose, cost, i, i};
      ++wave.model_count;
    } else {
      wave.sibling[model->last] = i;
      model->last = i;
      model->cost += cost;
    }
  }
  if (group) {
    std::sort(wave.models.data(), wave.models.data() + wave.model_count,
              [](const ModelWork& a, const ModelWork& b) { return a.cost > b.cost; });
  }
}

void RunLane(void* argument, unsigned lane) {
  auto& wave = *static_cast<Wave*>(argument);
  auto* base = wave.base;
  const auto prior_csr = simde_mm_getcsr();
  for (auto m = wave.next.fetch_add(1, std::memory_order_relaxed); m < wave.model_count;
       m = wave.next.fetch_add(1, std::memory_order_relaxed)) {
    for (auto i = wave.models[m].first; i != kMaxJobs; i = wave.sibling[i]) {
      auto& job = wave.jobs[i];
      auto& ctx = job.final_context;
      ctx = wave.initial;
      // Only the audited arithmetic routines run on the host pool. Each lane
      // has its own guest spill space, while the original caller owns publication.
      if (lane) ctx.r1.u64 = wave.stack_base + lane * kStackSize - 256;
      simde_mm_setcsr(wave.initial_csr);
      ctx.r31.u64 = job.node;
      ctx.r3.u64 = job.descriptor;
      ctx.r5.u64 = job.pose;
      ctx.fpscr.disableFlushMode();
      ctx.f1.f64 = double(std::bit_cast<float>(job.factor));
      const auto input =
          simde_mm_load_si128(reinterpret_cast<const simde__m128i*>(Address(base, job.node + 16)));
      simde_mm_store_si128(
          reinterpret_cast<simde__m128i*>(ctx.v1.u8),
          simde_mm_shuffle_epi8(
              input, simde_mm_load_si128(reinterpret_cast<const simde__m128i*>(VectorMaskL))));
      ctx.lr = 0x84726ACC;
      sub_84725580(ctx, base);
      if (job.output) {
        ctx.r3.u64 = job.descriptor;
        ctx.r4.u64 = job.output;
        ctx.lr = 0x84726AE0;
        sub_847259D0(ctx, base);
      }
      job.mxcsr = simde_mm_getcsr();
    }
  }
  simde_mm_setcsr(prior_csr);
}

void Publish(PPCContext& ctx, uint8_t* base, const Job& job) {
  if (!job.output) return;
  ctx.r3.u64 = job.descriptor;
  ctx.lr = 0x84726AE8;
  sub_847259A0(ctx, base);
  ctx.r4.u64 = ctx.r3.u64;
  ctx.r3.u64 = job.output;
  ctx.r5.s64 = 1;
  ctx.lr = 0x84726AF8;
  sub_84D5D578(ctx, base);
}

std::atomic<uint32_t> stack_base{0};
// The rare inline consumer can claim a queue directly. Keep it mutually
// exclusive with a native wave, including waves targeting a different channel.
SRWLOCK inline_exclusion = SRWLOCK_INIT;
constexpr uint32_t kFirstHead = 0x8562A4EC;
constexpr uint32_t kChannelStride = 20;

unsigned IndexOf(uint32_t head) {
  if (head < kFirstHead) return 4;
  uint32_t offset = head - kFirstHead;
  return offset % kChannelStride ? 4 : std::min<unsigned>(4, offset / kChannelStride);
}

class NativeWaveLease {
 public:
  NativeWaveLease() : acquired_(TryAcquireSRWLockExclusive(&inline_exclusion)) {}
  ~NativeWaveLease() {
    if (acquired_) ReleaseSRWLockExclusive(&inline_exclusion);
  }

  bool acquired() const { return acquired_; }

 private:
  bool acquired_;
};

}  // namespace

Ch2k8GeometryModelLease::Ch2k8GeometryModelLease(uint32_t descriptor)
    : slot_(REXCVAR_GET(ch2k8_native_geometry_jobs) && LaneCount() > 1 ? ModelSlot(descriptor)
                                                                       : kModelSlots) {
  if (slot_ != kModelSlots) AcquireSRWLockExclusive(&model_slots[slot_]);
}

Ch2k8GeometryModelLease::~Ch2k8GeometryModelLease() {
  if (slot_ != kModelSlots) ReleaseSRWLockExclusive(&model_slots[slot_]);
}

void Ch2k8RememberGeometryModel(uint32_t descriptor) {
  if (REXCVAR_GET(ch2k8_native_geometry_jobs) && LaneCount() > 1) {
    constructed_models[ModelSlot(descriptor)] = BackingAddress(descriptor);
  }
}

Ch2k8InlineGeometryLease::Ch2k8InlineGeometryLease()
    : acquired_(REXCVAR_GET(ch2k8_native_geometry_jobs) && LaneCount() > 1) {
  if (acquired_) AcquireSRWLockShared(&inline_exclusion);
}

Ch2k8InlineGeometryLease::~Ch2k8InlineGeometryLease() {
  if (acquired_) ReleaseSRWLockShared(&inline_exclusion);
}

thread_local bool model_waves = true;
thread_local unsigned batch_jobs, batch_models, batch_submissions;

bool Ch2k8RunNativeGeometry(PPCContext& ctx, uint8_t* base) {
  if (!REXCVAR_GET(ch2k8_native_geometry_jobs)) return false;
  const auto width = ScopeWidth();
  const auto channel = IndexOf(ctx.r30.u32);
  const auto csr = simde_mm_getcsr();
  if (width < 2 || channel >= 4 || (csr & 0x1F80) != 0x1F80) return false;
  NativeWaveLease ownership;
  if (!ownership.acquired()) return false;
  static thread_local Wave wave;
  wave.initial = ctx;
  wave.initial_csr = csr;
  wave.base = base;
  wave.length = 0;
  const auto head = WordAt(base, ctx.r30.u32);
  auto first = head;
  WaveLeases leases;
  // Group more of the queue without increasing geometry's worker count.
  const auto limit = std::min(width * (model_waves ? 6u : 2u), kMaxJobs);
  while (first && wave.length < limit) {
    auto& next = wave.jobs[wave.length];
    if ((first & 15) || !ContainsReadableRange(base, first, 40) ||
        !leases.Add(WordAt(base, first + 4)))
      break;
    const auto stop = wave.jobs.begin() + wave.length;
    if (!PrepareJob(base, first, next, model_waves) ||
        std::any_of(wave.jobs.begin(), stop, [&](const Job& previous) {
          return previous.node == next.node || !Independent(previous.access, next.access);
        })) {
      leases.RemoveLast();
      break;
    }
    ++wave.length;
    first = next.next;
  }
  if (wave.length < 2) return false;
  BuildModels(wave, model_waves);
  // A batch containing only one pose can still distribute its independent meshes.
  if (wave.model_count < 2) BuildModels(wave, false);
  wave.stack_base = stack_base.load(std::memory_order_acquire);
  if (!wave.stack_base) {
    const auto kernel = rex::system::kernel_state();
    if (!kernel) return false;
    // These persistent stacks belong to this runtime's guest system heap.
    wave.stack_base = kernel->memory()->SystemHeapAlloc(kStackSize * kMaxLanes, 0x1000);
    if (!wave.stack_base) return false;
    stack_base.store(wave.stack_base, std::memory_order_release);
  }
  auto expected = __builtin_bswap32(head);
  auto* link = const_cast<uint8_t*>(Address(base, ctx.r30.u32));
  if (!std::atomic_ref(*reinterpret_cast<uint32_t*>(link))
           .compare_exchange_strong(expected, __builtin_bswap32(first), std::memory_order_acq_rel))
    return false;
  wave.next.store(0, std::memory_order_relaxed);
  if (!Ch2k8WorkerPool::Shared().Run(std::min(width - 1, wave.model_count - 1), RunLane, &wave)) {
    RunLane(&wave, 0);
  }
  if (REXCVAR_GET(ch2k8_compare_model_waves)) {
    batch_jobs += wave.length;
    batch_models += wave.model_count;
    ++batch_submissions;
  }
  for (unsigned i = 0; i < wave.length; ++i) {
    const auto& job = wave.jobs[i];
    ctx = job.final_context;
    ctx.r1 = wave.initial.r1;
    simde_mm_setcsr(job.mxcsr);
    Publish(ctx, base, job);
  }
  if (REXCVAR_GET(ch2k8_compare_native_geometry_jobs)) {
    static thread_local unsigned jobs = 0, waves = 0;
    jobs += wave.length;
    if ((++waves & 127) == 1)
      REXLOG_INFO("CH2K8 native geometry width={} waves={} jobs={}", width, waves, jobs);
  }
  return true;
}

thread_local Clock::time_point geometry_batch_begin;
void Ch2k8BeginNativeGeometryBatch() {
  if (REXCVAR_GET(ch2k8_compare_model_waves)) {
    geometry_batch_begin = Clock::now();
    const auto seconds =
        std::chrono::duration_cast<std::chrono::seconds>(geometry_batch_begin - started).count();
    model_waves = (seconds / 6) % 2;
    batch_jobs = batch_models = batch_submissions = 0;
  } else if (REXCVAR_GET(ch2k8_compare_native_geometry_jobs)) {
    geometry_batch_begin = Clock::now();
  }
}
void Ch2k8EndNativeGeometryBatch(unsigned channel) {
  if (geometry_batch_begin == Clock::time_point{}) return;
  static thread_local unsigned sample = 0;
  const auto now = Clock::now();
  const auto phase =
      std::chrono::duration_cast<std::chrono::seconds>(geometry_batch_begin - started).count() / 6;
  const auto elapsed =
      std::chrono::duration<double, std::milli>(now - geometry_batch_begin).count();
  if ((++sample & 1) == 0) {
    if (REXCVAR_GET(ch2k8_compare_model_waves))
      REXLOG_INFO("CH2K8 geometry batch phase={} channel={} wall_ms={} jobs={} models={} submissions={}",
                  phase, channel, elapsed, batch_jobs, batch_models, batch_submissions);
    else
      REXLOG_INFO("CH2K8 geometry batch phase={} channel={} wall_ms={}", phase, channel, elapsed);
  }
  geometry_batch_begin = {};
}

#endif
