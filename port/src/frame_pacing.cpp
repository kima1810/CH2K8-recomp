#include "frame_pacing.h"

#ifdef _WIN32
#include <dxgi1_6.h>
#include <wrl/client.h>

#include <rex/logging.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <memory>
#include <mutex>
#include <new>
#include <unordered_map>

namespace {

using Microsoft::WRL::ComPtr;
using CreateChain = HRESULT(STDMETHODCALLTYPE*)(IDXGIFactory2*, IUnknown*, HWND,
    const DXGI_SWAP_CHAIN_DESC1*, const DXGI_SWAP_CHAIN_FULLSCREEN_DESC*, IDXGIOutput*,
    IDXGISwapChain1**);
using Present = HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain3*, UINT, UINT);
using Present1 = HRESULT(STDMETHODCALLTYPE*)(IDXGISwapChain3*, UINT, UINT,
                                              const DXGI_PRESENT_PARAMETERS*);
using Release = ULONG(STDMETHODCALLTYPE*)(IDXGISwapChain3*);

// These COM interface slots include all inherited IUnknown and DXGI methods.
constexpr size_t kFactoryCreateSwapChainForHwnd = 15;
constexpr size_t kFactory2Slots = 25;
constexpr size_t kFactory7Slots = 32;
constexpr size_t kChainRelease = 2;
constexpr size_t kChainPresent = 8;
constexpr size_t kChainPresent1 = 22;
constexpr size_t kChain3Slots = 40;
constexpr size_t kChain4Slots = 41;

template <typename T>
void**& Table(T* instance) {
  return *reinterpret_cast<void***>(instance);
}

template <typename Target, typename Source>
bool SameInterfaceAddress(Source* instance) {
  ComPtr<Target> target;
  return SUCCEEDED(instance->QueryInterface(IID_PPV_ARGS(&target))) &&
         static_cast<const void*>(target.Get()) == static_cast<const void*>(instance);
}

struct SwapChainTable {
  std::array<void*, kChain4Slots> methods{};
  Present present = nullptr;
  Present1 present1 = nullptr;
  Release release = nullptr;
  std::atomic<bool> logged{false};
};

std::mutex chains_mutex;
std::unordered_map<IDXGISwapChain3*, std::unique_ptr<SwapChainTable>> chains;

SwapChainTable& Find(IDXGISwapChain3* self) {
  std::lock_guard lock(chains_mutex);
  return *chains.at(self);
}

void TraceFirstPresent(SwapChainTable& table, HRESULT result) {
  if (SUCCEEDED(result) && !table.logged.exchange(true, std::memory_order_relaxed)) {
    REXLOG_INFO("CH2K8 monitor VSync active: DXGI sync interval 1");
  }
}

UINT VSyncFlags(UINT flags) {
  // RESTART cancels queued flips on every call. The monitor mode keeps normal
  // DXGI queue ordering and prevents a tearing flip.
  return flags & ~(DXGI_PRESENT_ALLOW_TEARING | DXGI_PRESENT_RESTART);
}

HRESULT STDMETHODCALLTYPE PresentAtRefresh(IDXGISwapChain3* self, UINT interval, UINT flags) {
  auto& table = Find(self);
  if (flags & DXGI_PRESENT_TEST) return table.present(self, interval, flags);
  const auto result = table.present(self, 1, VSyncFlags(flags));
  TraceFirstPresent(table, result);
  return result;
}

HRESULT STDMETHODCALLTYPE Present1AtRefresh(IDXGISwapChain3* self, UINT interval, UINT flags,
                                            const DXGI_PRESENT_PARAMETERS* parameters) {
  auto& table = Find(self);
  if (flags & DXGI_PRESENT_TEST) return table.present1(self, interval, flags, parameters);
  const auto result = table.present1(self, 1, VSyncFlags(flags), parameters);
  TraceFirstPresent(table, result);
  return result;
}

ULONG STDMETHODCALLTYPE ReleaseChain(IDXGISwapChain3* self) {
  const auto release = Find(self).release;
  const ULONG remaining = release(self);
  if (!remaining) {
    std::lock_guard lock(chains_mutex);
    chains.erase(self);
  }
  return remaining;
}

struct FactoryTable {
  std::array<void*, kFactory7Slots> methods{};
  HWND window = nullptr;
  IDXGIFactory2* factory = nullptr;
  void** original = nullptr;
  CreateChain create = nullptr;
};

FactoryTable factory_table;

HRESULT STDMETHODCALLTYPE CreateSynchronizedChain(
    IDXGIFactory2* self, IUnknown* device, HWND hwnd, const DXGI_SWAP_CHAIN_DESC1* descriptor,
    const DXGI_SWAP_CHAIN_FULLSCREEN_DESC* fullscreen, IDXGIOutput* output,
    IDXGISwapChain1** chain) {
  if (hwnd != factory_table.window || !descriptor || !chain) {
    return factory_table.create(self, device, hwnd, descriptor, fullscreen, output, chain);
  }
  auto configuration = *descriptor;
  configuration.Flags &= ~DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING;
  const auto result = factory_table.create(self, device, hwnd, &configuration, fullscreen, output,
                                          chain);
  if (FAILED(result)) return result;

  ComPtr<IDXGISwapChain3> target;
  const auto queried = (*chain)->QueryInterface(IID_PPV_ARGS(&target));
  if (FAILED(queried)) {
    (*chain)->Release();
    *chain = nullptr;
    return queried;
  }
  try {
    auto copy = std::make_unique<SwapChainTable>();
    const auto original = Table(target.Get());
    const auto slots = SameInterfaceAddress<IDXGISwapChain4>(target.Get())
        ? kChain4Slots : kChain3Slots;
    std::copy_n(original, slots, copy->methods.begin());
    copy->present = reinterpret_cast<Present>(original[kChainPresent]);
    copy->present1 = reinterpret_cast<Present1>(original[kChainPresent1]);
    copy->release = reinterpret_cast<Release>(original[kChainRelease]);
    copy->methods[kChainPresent] = reinterpret_cast<void*>(&PresentAtRefresh);
    copy->methods[kChainPresent1] = reinterpret_cast<void*>(&Present1AtRefresh);
    copy->methods[kChainRelease] = reinterpret_cast<void*>(&ReleaseChain);
    const auto methods = copy->methods.data();
    {
      std::lock_guard lock(chains_mutex);
      const auto installed = chains.emplace(target.Get(), std::move(copy)).second;
      if (!installed) return result;
      Table(target.Get()) = methods;
    }
  } catch (const std::bad_alloc&) {
    (*chain)->Release();
    *chain = nullptr;
    return E_OUTOFMEMORY;
  }
  return result;
}

}  // namespace

bool Ch2k8InstallMonitorVSync(IDXGIFactory2* factory, void* native_window) {
  if (!factory || !native_window || factory_table.create) return false;
  const auto original = Table(factory);
  // A factory may return the same pointer for newer interfaces. Preserve
  // their methods as well, including those used for monitor enumeration.
  size_t slots = kFactory2Slots;
  if (SameInterfaceAddress<IDXGIFactory7>(factory)) slots = kFactory7Slots;
  else if (SameInterfaceAddress<IDXGIFactory6>(factory)) slots = 30;
  else if (SameInterfaceAddress<IDXGIFactory5>(factory)) slots = 29;
  else if (SameInterfaceAddress<IDXGIFactory4>(factory)) slots = 28;
  else if (SameInterfaceAddress<IDXGIFactory3>(factory)) slots = 26;
  std::copy_n(original, slots, factory_table.methods.begin());
  factory_table.window = static_cast<HWND>(native_window);
  factory_table.factory = factory;
  factory_table.original = original;
  factory_table.create = reinterpret_cast<CreateChain>(original[kFactoryCreateSwapChainForHwnd]);
  factory_table.methods[kFactoryCreateSwapChainForHwnd] =
      reinterpret_cast<void*>(&CreateSynchronizedChain);
  Table(factory) = factory_table.methods.data();
  return true;
}
void Ch2k8RemoveMonitorVSync() {
  auto* factory = factory_table.factory;
  if (factory && Table(factory) == factory_table.methods.data()) {
    Table(factory) = factory_table.original;
  }
  factory_table.factory = nullptr;
}
#endif
