#include "shader_startup.h"

#include <rex/cvar.h>
#include <rex/filesystem.h>
#include <rex/logging.h>
#include <rex/system/interfaces/graphics.h>
#include <rex/ui/imgui_dialog.h>
#include <rex/ui/windowed_app_context.h>

#include <imgui.h>

#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <system_error>

#ifdef _WIN32
#include <windows.h>
#include <winternl.h>
#include <wrl/client.h>
#include <d3dkmthk.h>
#include <rex/ui/d3d12/d3d12_provider.h>
#else
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#endif

#if REX_HAS_VULKAN
#include <rex/ui/vulkan/provider.h>
#endif

namespace {

using Clock = std::chrono::steady_clock;

std::filesystem::path AppCacheRoot() {
#ifdef _WIN32
  wchar_t* value = nullptr;
  if (_wdupenv_s(&value, nullptr, L"LOCALAPPDATA") == 0 && value) {
    const std::unique_ptr<wchar_t, decltype(&std::free)> local(value, &std::free);
    auto directory = std::filesystem::path(local.get());
    if (directory.is_absolute()) return directory / "CH2K8" / "Cache";
  }
#else
  if (const auto* cache = std::getenv("XDG_CACHE_HOME")) {
    auto directory = std::filesystem::path(cache);
    if (directory.is_absolute()) return directory / "CH2K8";
  }
  if (const auto* home = std::getenv("HOME")) {
    auto directory = std::filesystem::path(home);
    if (directory.is_absolute()) return directory / ".cache" / "CH2K8";
  }
#endif
  return {};
}

#ifdef _WIN32
uint64_t DriverVersion(IDXGIAdapter& adapter, LUID luid) {
  LARGE_INTEGER version{};
  if (SUCCEEDED(adapter.CheckInterfaceSupport(__uuidof(IDXGIDevice), &version)) &&
      version.QuadPart) return uint64_t(version.QuadPart);

  auto gdi = GetModuleHandleW(L"gdi32.dll");
  if (!gdi) return 0;
  auto open = reinterpret_cast<PFND3DKMT_OPENADAPTERFROMLUID>(
      GetProcAddress(gdi, "D3DKMTOpenAdapterFromLuid"));
  auto query = reinterpret_cast<PFND3DKMT_QUERYADAPTERINFO>(
      GetProcAddress(gdi, "D3DKMTQueryAdapterInfo"));
  auto close = reinterpret_cast<PFND3DKMT_CLOSEADAPTER>(
      GetProcAddress(gdi, "D3DKMTCloseAdapter"));
  D3DKMT_OPENADAPTERFROMLUID opened{};
  opened.AdapterLuid = luid;
  if (!open || !query || !close || open(&opened) < 0) return 0;
  D3DKMT_UMD_DRIVER_VERSION umd{};
  D3DKMT_QUERYADAPTERINFO request{opened.hAdapter, KMTQAITYPE_UMD_DRIVER_VERSION,
                                 &umd, sizeof(umd)};
  const auto status = query(&request);
  const D3DKMT_CLOSEADAPTER closing{opened.hAdapter};
  close(&closing);
  return status < 0 ? 0 : uint64_t(umd.DriverVersion.QuadPart);
}
#endif

std::string CacheProfile(rex::system::IGraphicsSystem& graphics) {
  const auto flag = [](const char* name) { return rex::cvar::Query<bool>(name); };
#ifdef _WIN32
  if (auto* provider = dynamic_cast<rex::ui::d3d12::D3D12Provider*>(graphics.provider())) {
    const auto raw_target = rex::cvar::GetFlagByName("render_target_path_d3d12");
    const auto target = raw_target == "rov" ? "rov" : raw_target == "rtv" ? "rtv" : "auto";
    const auto luid = provider->GetDevice()->GetAdapterLuid();
    Microsoft::WRL::ComPtr<IDXGIFactory4> factory;
    Microsoft::WRL::ComPtr<IDXGIAdapter> adapter;
    DXGI_ADAPTER_DESC desc{};
    if (SUCCEEDED(provider->GetDXGIFactory()->QueryInterface(IID_PPV_ARGS(&factory))) &&
        SUCCEEDED(factory->EnumAdapterByLuid(luid, IID_PPV_ARGS(&adapter))) &&
        SUCCEEDED(adapter->GetDesc(&desc))) {
      return fmt::format("d3d12-{:04x}-{:04x}-{:08x}-{:x}-{:x}-{}-{}{}{}{}{}",
                         desc.VendorId, desc.DeviceId, desc.SubSysId, desc.Revision,
                         DriverVersion(*adapter.Get(), luid), target, flag("d3d12_bindless"),
                         flag("dxbc_switch"), flag("ch2k8_rtv_texture_signs"),
                         flag("ch2k8_rtv_texture_fetch"), flag("ch2k8_native_vertex_fetch"));
    }
    // Backend records hold guest code and pipeline descriptions. A driver
    // that does not report its identity still compiles every native PSO.
    return fmt::format("d3d12-portable-{}-{}{}{}{}{}", target, flag("d3d12_bindless"),
                       flag("dxbc_switch"), flag("ch2k8_rtv_texture_signs"),
                       flag("ch2k8_rtv_texture_fetch"), flag("ch2k8_native_vertex_fetch"));
  }
#endif
#if REX_HAS_VULKAN
  if (auto* provider = dynamic_cast<rex::ui::vulkan::VulkanProvider*>(graphics.provider())) {
    const auto& properties = provider->vulkan_device()->properties();
    const auto raw_target = rex::cvar::GetFlagByName("render_target_path_vulkan");
    const auto target = raw_target == "fsi" ? "fsi" : raw_target == "fbo" ? "fbo" : "auto";
    return fmt::format("vulkan-{:04x}-{:04x}-{:x}-{:x}-{}-{}",
                       properties.vendorID, properties.deviceID, unsigned(properties.driverID),
                       properties.driverVersion, target, flag("vulkan_dynamic_rendering"));
  }
#endif
  return {};
}

class PreparationDialog final : public rex::ui::ImGuiDialog {
 public:
  explicit PreparationDialog(rex::ui::ImGuiDrawer* drawer) : ImGuiDialog(drawer) {}

 private:
  void OnDraw(ImGuiIO&) override {
    const auto* viewport = ImGui::GetMainViewport();
    ImGui::SetNextWindowPos(viewport->GetCenter(), ImGuiCond_Always, ImVec2(0.5f, 0.5f));
    if (ImGui::Begin("Preparing shaders and pipelines", nullptr,
                     ImGuiWindowFlags_AlwaysAutoResize | ImGuiWindowFlags_NoCollapse |
                         ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoMove)) {
      ImGui::TextUnformatted("Loading pipelines learned during earlier play.");
      ImGui::ProgressBar(-float(ImGui::GetTime()), ImVec2(340, 0), "");
    }
    ImGui::End();
  }
};

void ImportLegacyCache(const std::filesystem::path& source, const std::filesystem::path& target,
                       uint32_t title_id) {
  std::error_code error;
  const auto from = source / "shaders" / "shareable";
  if (!std::filesystem::is_directory(from, error) || source == target) return;
  const auto to = target / "shaders" / "shareable";
  std::filesystem::create_directories(to, error);
  if (error) return;

  const auto name = fmt::format("{:08X}", title_id);
  // These are the SDK's replay inputs. Its reader validates their revision,
  // API, integrity and available shaders before it builds current-device PSOs.
  if (!std::filesystem::exists(to / (name + ".xsh"), error)) {
    const bool copied = std::filesystem::copy_file(
        from / (name + ".xsh"), to / (name + ".xsh"),
        std::filesystem::copy_options::skip_existing, error);
    if (!copied) return;
    for (const auto* extension : {".rtv.d3d12.xpso", ".rov.d3d12.xpso",
                                  ".fbo.vk.xpso", ".fsi.vk.xpso"}) {
      std::filesystem::copy_file(from / (name + extension), to / (name + extension),
                                 std::filesystem::copy_options::skip_existing, error);
    }
    REXLOG_INFO("CH2K8 imported previously observed shader storage");
  }
}

}  // namespace

struct Ch2k8ShaderStartup::CacheLock {
#ifdef _WIN32
  HANDLE handle = INVALID_HANDLE_VALUE;
  bool Acquire(const std::filesystem::path& path) {
    handle = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, OPEN_ALWAYS,
                         FILE_ATTRIBUTE_NORMAL, nullptr);
    return handle != INVALID_HANDLE_VALUE;
  }
  ~CacheLock() {
    if (handle != INVALID_HANDLE_VALUE) CloseHandle(handle);
  }
#else
  int handle = -1;
  bool Acquire(const std::filesystem::path& path) {
    handle = open(path.c_str(), O_CREAT | O_WRONLY | O_CLOEXEC, 0600);
    return handle >= 0 && flock(handle, LOCK_EX | LOCK_NB) == 0;
  }
  ~CacheLock() {
    if (handle >= 0) close(handle);
  }
#endif
};

Ch2k8ShaderStartup::Ch2k8ShaderStartup() = default;
Ch2k8ShaderStartup::~Ch2k8ShaderStartup() { Stop(); }

bool Ch2k8ShaderStartup::Start(rex::system::IGraphicsSystem& graphics,
                               rex::ui::WindowedAppContext& ui, rex::ui::ImGuiDrawer* drawer,
                               uint32_t title_id, const std::filesystem::path& configured_root,
                               bool override_root, std::function<void()> launch) {
  if (!title_id) return false;
  auto root = configured_root;
  if (!override_root) {
    const auto app_cache = AppCacheRoot();
    const auto profile = CacheProfile(graphics);
    if (!app_cache.empty() && !profile.empty()) root = app_cache / "Pipelines" / profile;
  }
  if (root.empty()) return false;
  std::error_code error;
  std::filesystem::create_directories(root / "shaders" / "shareable", error);
  auto lock = std::make_unique<CacheLock>();
  if (error || !lock->Acquire(root / ".ch2k8-cache.lock")) {
    REXLOG_WARN("CH2K8 could not exclusively open shader storage at {}; continuing with memory-only pipelines",
                rex::path_to_utf8(root));
    return false;
  }
  lock_ = std::move(lock);

  const auto legacy = override_root ? std::filesystem::path{} : configured_root;
  if (drawer) progress_ = std::make_unique<PreparationDialog>(drawer);
  ready_ = std::make_shared<std::function<void()>>(std::move(launch));
  const auto compile = [&graphics, root, legacy, title_id] {
    const auto started = Clock::now();
    REXLOG_INFO("CH2K8 preparing shaders: {}", rex::path_to_utf8(root));
    if (!legacy.empty()) ImportLegacyCache(legacy, root, title_id);
    graphics.InitializeShaderStorage(root, title_id, true);
    const auto ms = std::chrono::duration<double, std::milli>(Clock::now() - started).count();
    REXLOG_INFO("CH2K8 shader preparation complete in {:.2f} ms", ms);
  };
  std::weak_ptr<std::function<void()>> pending = ready_;
  try {
    worker_ = std::thread([this, &ui, pending, compile] {
      compile();
      ui.CallInUIThreadDeferred([this, pending] {
        if (auto resume = pending.lock()) {
          Finish();
          (*resume)();
        }
      });
    });
  } catch (const std::system_error&) {
    // If thread creation is unavailable, use the same blocking SDK path.
    auto resume = ready_;
    compile();
    Finish();
    (*resume)();
  }
  return true;
}

void Ch2k8ShaderStartup::Finish() {
  if (worker_.joinable()) worker_.join();
  progress_.reset();
  ready_.reset();
}

void Ch2k8ShaderStartup::Stop() {
  ready_.reset();
  Finish();
}
