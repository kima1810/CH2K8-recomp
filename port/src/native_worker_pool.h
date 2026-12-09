#pragma once

#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))
#include <windows.h>
#pragma comment(lib, "Synchronization.lib")

#include <algorithm>
#include <atomic>
#include <bit>
#include <mutex>
#include <system_error>
#include <thread>
#include <vector>

class Ch2k8WorkerPool {
 public:
  using RunLane = void (*)(void*, unsigned);

  static Ch2k8WorkerPool& Shared() {
    static Ch2k8WorkerPool pool;
    return pool;
  }

  static unsigned AvailableCores() {
    DWORD_PTR affinity, system;
    if (GetProcessAffinityMask(GetCurrentProcess(), &affinity, &system)) {
      return std::popcount(affinity);
    }
    return std::thread::hardware_concurrency();
  }

  ~Ch2k8WorkerPool() {
    stopping_ = true;
    generation_.fetch_add(1, std::memory_order_release);
    WakeByAddressAll(&generation_);
    for (auto& worker : workers_) worker.join();
  }

  // The caller is lane zero. A failed submission has executed no work.
  bool Run(unsigned additional, RunLane body, void* argument) {
    std::unique_lock submit(submit_, std::try_to_lock);
    if (!submit.owns_lock() || !additional) return false;
    try {
      while (workers_.size() < additional) {
        const auto seen = generation_.load(std::memory_order_relaxed);
        const auto lane = unsigned(workers_.size() + 1);
        workers_.emplace_back([this, lane, seen] { Worker(lane, seen); });
      }
    } catch (const std::system_error&) {
      if (workers_.empty()) return false;
    }
    active_ = std::min(additional, unsigned(workers_.size()));
    remaining_.store(uint32_t(workers_.size()), std::memory_order_relaxed);
    body_ = body;
    argument_ = argument;
    generation_.fetch_add(1, std::memory_order_release);
    WakeByAddressAll(&generation_);
    body_(argument_, 0);
    for (auto count = remaining_.load(std::memory_order_acquire); count;
         count = remaining_.load(std::memory_order_acquire)) {
      WaitOnAddress(&remaining_, &count, sizeof(count), INFINITE);
    }
    return true;
  }

 private:
  void Worker(unsigned lane, uint32_t seen) {
    for (;;) {
      const auto generation = generation_.load(std::memory_order_acquire);
      if (generation == seen) {
        WaitOnAddress(&generation_, &seen, sizeof(seen), INFINITE);
        continue;
      }
      seen = generation;
      if (stopping_.load(std::memory_order_acquire)) return;
      if (lane <= active_) body_(argument_, lane);
      if (remaining_.fetch_sub(1, std::memory_order_acq_rel) == 1) {
        WakeByAddressSingle(&remaining_);
      }
    }
  }

  static_assert(std::atomic<uint32_t>::is_always_lock_free);
  std::mutex submit_;
  std::vector<std::thread> workers_;
  unsigned active_ = 0;
  RunLane body_ = nullptr;
  void* argument_ = nullptr;
  std::atomic<uint32_t> remaining_{0};
  std::atomic<uint32_t> generation_{0};
  std::atomic<bool> stopping_{false};
};
#endif
