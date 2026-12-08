#include "generated/default/ch2k8_init.h"
#include "boot_demo_benchmark.h"

#include <rex/cvar.h>
#include <rex/logging.h>

#include <array>
#include <atomic>
#include <bit>
#include <string_view>

REXCVAR_DEFINE_BOOL(ch2k8_fixed_boot_demo, false, "CH2K8/Diagnostics",
                    "Boot into the fixed Duke and North Carolina tipoff benchmark")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

namespace {
constexpr uint32_t kSchoolNameOffset = 8;
constexpr uint32_t kTeamIndexOffset = 350;
constexpr uint16_t kDukeTeamIndex = 11;
constexpr uint16_t kNorthCarolinaTeamIndex = 16;
constexpr uint32_t kGameState = 0x859FD760;
constexpr uint32_t kTipoffPhase = 6;
constexpr uint32_t kPrimaryCamera = 0x84F6B120;
constexpr uint32_t kGameRandom = 0x8576DFA8;
constexpr uint32_t kSecondaryRandom = 0x85D803C8;
constexpr uint32_t kUpdateDeltaOffset = 244;
constexpr uint32_t kRandomFloatBase = 0x820009D8;
// The two active roster lists used by the stock opening formation.
constexpr std::array<uint32_t, 2> kTipoffRosters{0x858B67F0, 0x858B6840};
constexpr uint32_t kFirstPlayerOffset = 32;
constexpr uint32_t kPlayerTransformOffset = 28;
constexpr uint32_t kNextPlayerOffset = 96;
constexpr uint32_t kPlayerRoleOffset = 108;
constexpr uint32_t kPlayerPositionOffset = 48;
constexpr size_t kPlayersOnCourt = 5;

// Fill the original 55-word additive generator with a repeatable seed.
uint64_t NextSeedWord(uint64_t& state) {
  state += 0x9E3779B97F4A7C15ULL;
  uint64_t word = (state ^ (state >> 30)) * 0xBF58476D1CE4E5B9ULL;
  word = (word ^ (word >> 27)) * 0x94D049BB133111EBULL;
  return word ^ (word >> 31);
}

void SeedDemoRandom(uint8_t* base, uint32_t address, uint64_t seed) {
  REX_STORE_U32(address, 0);
  REX_STORE_U32(address + 4, 31);
  for (uint32_t i = 0; i < 55; ++i) {
    REX_STORE_U64(address + 8 + i * 8, NextSeedWord(seed));
  }
}

struct TickRandom {
  void Reset(uint64_t seed) {
    i = 0;
    j = 31;
    for (auto& word : ring) word = NextSeedWord(seed);
  }

  uint64_t Next() {
    const uint64_t result = ring[i] += ring[j];
    i = i ? i - 1 : 54;
    j = j ? j - 1 : 54;
    return result;
  }

  std::array<uint64_t, 55> ring{};
  uint32_t i = 0, j = 31;
  uint32_t phase = UINT32_MAX;
  uint32_t tick = 0;
  bool active = false;
};

thread_local TickRandom tick_random;

struct TipoffState {
  bool camera_fixed = false;
  bool held = false;
};
thread_local TipoffState tipoff;
std::atomic<bool> tipoff_ready{false};

struct DemoTeams;
thread_local DemoTeams* boot_demo_teams = nullptr;

struct DemoTeams {
  DemoTeams() : previous(boot_demo_teams) { boot_demo_teams = this; }
  ~DemoTeams() { boot_demo_teams = previous; }

  uint32_t duke = 0;
  uint32_t north_carolina = 0;
  DemoTeams* const previous;
};

bool TeamHasSchoolName(uint8_t* base, uint32_t team, std::u16string_view name) {
  const uint32_t address = REX_LOAD_U32(team + kSchoolNameOffset);
  if (!address) return false;
  for (uint32_t i = 0; i < name.size(); ++i) {
    if (REX_LOAD_U16(address + i * 2) != name[i]) return false;
  }
  return REX_LOAD_U16(address + static_cast<uint32_t>(name.size()) * 2) == 0;
}

void LogBootDemoPlayerPositions(uint8_t* base) {
  std::array<std::array<std::array<uint32_t, 3>, kPlayersOnCourt>, kTipoffRosters.size()>
      positions{};
  for (size_t side = 0; side < kTipoffRosters.size(); ++side) {
    uint32_t found = 0;
    uint32_t player = REX_LOAD_U32(kTipoffRosters[side] + kFirstPlayerOffset);
    for (unsigned visited = 0; player && visited < 20; ++visited) {
      const uint32_t role = REX_LOAD_U32(player + kPlayerRoleOffset);
      if (role >= 1 && role <= kPlayersOnCourt) {
        const uint32_t bit = 1u << (role - 1);
        const uint32_t transform = REX_LOAD_U32(player + kPlayerTransformOffset);
        if (!transform || (found & bit)) return;
        auto& position = positions[side][role - 1];
        for (uint32_t axis = 0; axis < position.size(); ++axis) {
          position[axis] = REX_LOAD_U32(transform + kPlayerPositionOffset + axis * 4);
        }
        found |= bit;
      }
      player = REX_LOAD_U32(player + kNextPlayerOffset);
    }
    if (player || found != (1u << kPlayersOnCourt) - 1) return;
  }
  for (size_t side = 0; side < positions.size(); ++side) {
    for (size_t slot = 0; slot < positions[side].size(); ++slot) {
      const auto& [x, y, z] = positions[side][slot];
      REXLOG_INFO("CH2K8_BOOT_DEMO_POSITION side={} role={} xyz={:08x}/{:08x}/{:08x}",
                  side, slot + 1, x, y, z);
    }
  }
}
}  // namespace

bool Ch2k8BootDemoEnabled() {
  return REXCVAR_GET(ch2k8_fixed_boot_demo);
}

bool Ch2k8BootDemoActive(uint8_t* base) {
  return Ch2k8BootDemoEnabled() && REX_LOAD_U32(0x85632B60) != 0;
}

bool Ch2k8HoldBootDemoTipoff(uint8_t* base) {
  if (!Ch2k8BootDemoActive(base) || REX_LOAD_U32(kGameState) != kTipoffPhase) {
    if (tipoff.held) tipoff_ready.store(false, std::memory_order_release);
    tipoff = {};
    return false;
  }
  if (!tipoff.held) {
    // Give the stock tipoff tick time to position the players and camera.
    const float elapsed = std::bit_cast<float>(REX_LOAD_U32(kGameState + 8));
    if (!tipoff.camera_fixed || !(elapsed >= 2.0f)) return false;
    LogBootDemoPlayerPositions(base);
    tipoff.held = true;
    tipoff_ready.store(true, std::memory_order_release);
    REXLOG_INFO("CH2K8_BOOT_DEMO_TIPOFF held phase={} elapsed={} ticks={}",
                kTipoffPhase, elapsed, tick_random.tick);
  }
  return true;
}

bool Ch2k8BootDemoTipoffHeld() {
  return tipoff_ready.load(std::memory_order_acquire);
}

Ch2k8BootDemoTick::Ch2k8BootDemoTick(const PPCContext& ctx, uint8_t* base) {
  if (!Ch2k8BootDemoActive(base)) return;
  const uint32_t phase = REX_LOAD_U32(kGameState);
  if (phase != tick_random.phase) {
    tick_random.phase = phase;
    tick_random.tick = 0;
  }
  // Use a private generator for this update. Calls outside the gameplay tick
  // keep using guest state, including calls from rendering and loading workers.
  const auto seed = 0x4348324B38000000ULL | (uint64_t(phase & 0xFF) << 16) |
                    (tick_random.tick++ & 0xFFFF);
  tick_random.Reset(seed);
  tick_random.active = true;
  active_ = true;
  REX_STORE_U32(ctx.r3.u32 + kUpdateDeltaOffset, std::bit_cast<uint32_t>(1.0f / 60.0f));
}

Ch2k8BootDemoTick::~Ch2k8BootDemoTick() {
  if (active_) tick_random.active = false;
}

bool Ch2k8BootDemoRandom(PPCContext& ctx, uint8_t* base, bool floating) {
  if (!tick_random.active || ctx.r3.u32 != kGameRandom) return false;
  const uint64_t word = tick_random.Next();
  if (floating) {
    const uint32_t whole = REX_LOAD_U32(kRandomFloatBase);
    const float base_value = std::bit_cast<float>(whole);
    const float mixed = std::bit_cast<float>(whole | static_cast<uint32_t>(word & 0x7FFFFF));
    ctx.f1.f64 = double(mixed - base_value);
  } else {
    ctx.r3.u64 = word;
  }
  return true;
}

void Ch2k8SetBootDemoCamera(const PPCContext& ctx, uint8_t* base) {
  if (!Ch2k8BootDemoActive(base) || ctx.r3.u32 != kPrimaryCamera ||
      REX_LOAD_U32(kGameState) != kTipoffPhase) return;

  // Stock Cameron Indoor tipoff view, captured from the primary camera.
  // Supply position, forward, up and right to the game's existing view setter.
  constexpr std::array<std::array<uint32_t, 4>, 4> pose{{
      {0xC2960F1E, 0x430C3CCB, 0xC4946B2D, 0x3F800000},
      {0x3D80F448, 0x3D657DC3, 0x3F7F16CE, 0},
      {0xBB6790D8, 0x3F7F990C, 0xBD6508CF, 0},
      {0xBF7F7D8A, 0, 0x3D812837, 0},
  }};
  const std::array vectors{ctx.r4.u32, ctx.r5.u32, ctx.r6.u32, ctx.r7.u32};
  for (size_t i = 0; i < vectors.size(); ++i) {
    for (uint32_t lane = 0; lane < pose[i].size(); ++lane) {
      REX_STORE_U32(vectors[i] + 4 * lane, pose[i][lane]);
    }
  }
  tipoff.camera_fixed = true;
}

void Ch2k8RunBootDemoSelector(PPCContext& ctx, uint8_t* base) {
  if (!Ch2k8BootDemoEnabled()) {
    sub_84BFDBD0(ctx, base);
    return;
  }
  SeedDemoRandom(base, kGameRandom, 0x4348324B38ULL);
  SeedDemoRandom(base, kSecondaryRandom, 0x5449504F4646ULL);
  DemoTeams teams;
  sub_84BFDBD0(ctx, base);
}

void Ch2k8ConsiderBootDemoTeam(uint8_t* base, uint32_t team) {
  if (!boot_demo_teams || !team) return;
  const auto index = REX_LOAD_U16(team + kTeamIndexOffset);
  if (index == kDukeTeamIndex && TeamHasSchoolName(base, team, u"Duke")) {
    boot_demo_teams->duke = team;
  } else if (index == kNorthCarolinaTeamIndex && TeamHasSchoolName(base, team, u"North Carolina")) {
    boot_demo_teams->north_carolina = team;
  }
}

void Ch2k8CommitBootDemoTeams(PPCContext& ctx, uint8_t* base) {
  if (!boot_demo_teams) return;
  const auto duke = boot_demo_teams->duke;
  const auto north_carolina = boot_demo_teams->north_carolina;
  if (!duke || !north_carolina) {
    REXLOG_WARN("CH2K8_BOOT_DEMO fixed_matchup_unavailable duke={} north_carolina={}",
                duke != 0, north_carolina != 0);
    return;
  }
  // The original setters use the first team's arena and keep the game's
  // uniforms, team loading and game-mode setup in their original order.
  ctx.r27.u64 = duke;
  ctx.r28.u64 = north_carolina;
  REXLOG_INFO("CH2K8_BOOT_DEMO matchup=duke_vs_north_carolina first_team={} second_team={}",
              REX_LOAD_U16(duke + kTeamIndexOffset),
              REX_LOAD_U16(north_carolina + kTeamIndexOffset));
}
