#pragma once

#include <cstdint>

struct PPCContext;

bool Ch2k8BootDemoEnabled();
bool Ch2k8BootDemoActive(uint8_t* base);
bool Ch2k8HoldBootDemoTipoff(uint8_t* base);
bool Ch2k8BootDemoTipoffHeld();
bool Ch2k8BootDemoRandom(PPCContext& ctx, uint8_t* base, bool floating);

class Ch2k8BootDemoTick {
 public:
  Ch2k8BootDemoTick(const PPCContext& ctx, uint8_t* base);
  ~Ch2k8BootDemoTick();
  Ch2k8BootDemoTick(const Ch2k8BootDemoTick&) = delete;
  Ch2k8BootDemoTick& operator=(const Ch2k8BootDemoTick&) = delete;

 private:
  bool active_ = false;
};

void Ch2k8SetBootDemoCamera(const PPCContext& ctx, uint8_t* base);
void Ch2k8RunBootDemoSelector(PPCContext& ctx, uint8_t* base);
void Ch2k8ConsiderBootDemoTeam(uint8_t* base, uint32_t team);
void Ch2k8CommitBootDemoTeams(PPCContext& ctx, uint8_t* base);
