#pragma once

#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <thread>

namespace rex::system {
class IGraphicsSystem;
}
namespace rex::ui {
class ImGuiDialog;
class ImGuiDrawer;
class WindowedAppContext;
}

class Ch2k8ShaderStartup {
 public:
  Ch2k8ShaderStartup();
  ~Ch2k8ShaderStartup();

  // Returns false when the title can proceed without persistent storage.
  bool Start(rex::system::IGraphicsSystem& graphics, rex::ui::WindowedAppContext& ui,
             rex::ui::ImGuiDrawer* drawer, uint32_t title_id,
             const std::filesystem::path& configured_root, bool override_root,
             std::function<void()> launch);
  void Stop();

 private:
  void Finish();
  struct CacheLock;
  std::unique_ptr<CacheLock> lock_;
  std::unique_ptr<rex::ui::ImGuiDialog> progress_;
  std::shared_ptr<std::function<void()>> ready_;
  std::thread worker_;
};
