#pragma once

#ifdef _WIN32
struct IDXGIFactory2;

// Install before attaching the game's presenter. Keep the factory alive until
// the game window has detached from its presenter.
bool Ch2k8InstallMonitorVSync(IDXGIFactory2* factory, void* native_window);
void Ch2k8RemoveMonitorVSync();
#endif
