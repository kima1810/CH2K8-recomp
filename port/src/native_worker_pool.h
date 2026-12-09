#pragma once

#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))
#include <windows.h>
#pragma comment(lib, "Synchronization.lib")

#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <mutex>
#include <system_error>
#include <thread>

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
    stopping_.store(true, std::memory_order_release);
    for (unsigned i = 0; i < started_; ++i) {
      workers_[i].task.store(&stop_, std::memory_order_release);
      WakeByAddressSingle(&workers_[i].task);
    }
    for (unsigned i = 0; i < started_; ++i) workers_[i].thread.join();
  }

  // Reserve only idle lanes. Multiple guest callers can use the pool at once
  // and keep ownership of publication and fallback for their own batch.
  bool Run(unsigned additional, RunLane body, void* argument) {
    if (!additional) return false;
    Submission submission{body, argument};
    {
      std::unique_lock dispatch(dispatch_, std::try_to_lock);
      if (!dispatch.owns_lock()) return false;

      std::array<Worker*, kMaximumWorkers> idle;
      unsigned count = 0;
      for (unsigned i = 0; i < started_ && count < additional; ++i) {
        if (!workers_[i].task.load(std::memory_order_acquire)) idle[count++] = &workers_[i];
      }
      while (count < additional && started_ < capacity_) {
        auto& worker = workers_[started_];
        try {
          worker.thread = std::thread([this, &worker] { Work(worker); });
        } catch (const std::system_error&) {
          break;
        }
        ++started_;
        idle[count++] = &worker;
      }
      if (!count) return false;

      submission.remaining.store(count, std::memory_order_relaxed);
      for (unsigned i = 0; i < count; ++i) {
        auto& worker = *idle[i];
        worker.lane = i + 1;
        worker.task.store(&submission, std::memory_order_release);
        WakeByAddressSingle(&worker.task);
      }
    }
    body(argument, 0);
    for (;;) {
      auto completion = completion_.load(std::memory_order_acquire);
      if (!submission.remaining.load(std::memory_order_acquire)) break;
      WaitOnAddress(&completion_, &completion, sizeof(completion), INFINITE);
    }
    return true;
  }

 private:
  struct Submission {
    RunLane body;
    void* argument;
    std::atomic<unsigned> remaining{0};
  };

  struct Worker {
    std::atomic<Submission*> task{nullptr};
    std::thread thread;
    unsigned lane = 0;
  };

  void Work(Worker& worker) {
    for (;;) {
      auto* task = worker.task.load(std::memory_order_acquire);
      if (!task) {
        if (stopping_.load(std::memory_order_acquire)) return;
        WaitOnAddress(&worker.task, &task, sizeof(task), INFINITE);
        continue;
      }
      if (task == &stop_) return;
      task->body(task->argument, worker.lane);
      // Release this lane as soon as its work finishes. The old caller still
      // joins its own submission before returning or publishing guest writes.
      worker.task.store(nullptr, std::memory_order_release);
      if (task->remaining.fetch_sub(1, std::memory_order_acq_rel) == 1) {
        // The caller can release its stack submission immediately after the
        // decrement. Signal completion through storage owned by the pool.
        completion_.fetch_add(1, std::memory_order_release);
        WakeByAddressAll(&completion_);
      }
    }
  }

  static constexpr unsigned kMaximumWorkers = 8;
  static unsigned Capacity() {
    const auto cores = AvailableCores();
    return std::min(kMaximumWorkers, cores > 3 ? cores - 3 : cores > 1 ? 1u : 0u);
  }

  static_assert(std::atomic<Submission*>::is_always_lock_free);
  static_assert(std::atomic<unsigned>::is_always_lock_free);
  std::mutex dispatch_;
  std::atomic<unsigned> completion_{0};
  std::atomic<bool> stopping_{false};
  std::array<Worker, kMaximumWorkers> workers_;
  Submission stop_{nullptr, nullptr};
  const unsigned capacity_ = Capacity();
  unsigned started_ = 0;
};
#endif
