// Actual camera hook: flat/menu/session-loss transitions, without guest code or a headset.
bool mnk_mode = false;
#define REXCVAR_QUERY(type, name) name
#include "../../src/hooks/vr_head_pose.cpp"
#include <cstdio>
#include <vector>
bool vr_cull_scale = true;
bool forza_minimap_camera = false;
bool active = false, online = false;
uint32_t activity = 1;
forza::drone::Controls keys;
namespace forza {
drone::Controls drone::Keyboard() { return keys; }
void ReplayHud(bool, bool, double, double, double) {}
bool NetworkOn() { return online; }
bool LiveLocalActivity(uint32_t& presence, uint32_t& region) {
  presence = activity; region = 0;
  return true;
}
std::optional<LiveSessionView> LiveCurrentSession() { return std::nullopt; }
}
float exposure = 1;
int exposure_writes = 0;
namespace forza::xr {
bool CockpitActive() { return active; }
bool SessionRunning() { return active; }
bool Tracing() { return false; }
bool CockpitView(vr::HeadTransform&, float& fov, float& aspect, uint32_t& tag) {
  fov = 1.9f; aspect = 1.2f; tag = 1; return true;
}
void RememberPosedView(uint32_t, const uint8_t*) {}
void OnRenderView(uint32_t, const uint8_t*) {}
void NoteView(uint32_t, const char*, float, bool) {}
void Recenter() {}
void SetCockpitParallaxTest(int) {}
}
namespace forza::world_detail {
void ScaleExposureAdaptation(uint8_t*, float scale) { exposure = scale; ++exposure_writes; }
}
extern "C" {
REX_FUNC(__imp__sub_82853DD0) {}
REX_FUNC(__imp__sub_8284EF98) {}
REX_FUNC(__imp__sub_825A9D20) {}
REX_FUNC(__imp__sub_829A4860) {}
REX_FUNC(__imp__sub_823EB7A0) {}
}
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "camera FAIL line %d: %s (exposure=%g, cull=%g)\n", __LINE__, #x, exposure, cull_scale.load()); return 1; } } while (false)
void Store32(uint8_t* p, uint32_t value) {
  p[0] = uint8_t(value >> 24); p[1] = uint8_t(value >> 16);
  p[2] = uint8_t(value >> 8); p[3] = uint8_t(value);
}
int main() {
  std::vector<uint8_t> memory(0x120000);
  auto* base = memory.data();
  constexpr uint32_t director = 0x100000, camera = 0x110000;
  Store32(base + director + kActiveCamera, camera);
  Store32(base + camera, FORZA_ADDR(0x82075DD4));
  PutFloat(base + director + kFov, 1.0821f);
  { PosedView view(base, director, "view"); }
  CHECK(exposure_writes == 0 && cull_scale == 1);
  // Cockpit -> menu/lost session -> cockpit again. Frustum calls must not clear the pose.
  for (int transition = 0; transition < 2; ++transition) {
    active = true;
    { PosedView view(base, director, "view"); }
    CHECK(exposure == float(vr_exposure_speed) && cull_scale < 1);
    { PosedView view(base, director, "frustum"); }
    CHECK(exposure == float(vr_exposure_speed) && cull_scale < 1);
    active = false;
    // The frustum may be the first hook after a lost session, without a valid director.
    { PosedView view(base, transition ? 0 : director, transition ? "frustum" : "view"); }
    CHECK(exposure == 1 && cull_scale == 1);
    CHECK(!xr_view.valid);
    const int writes = exposure_writes;
    { PosedView view(base, director, "view"); }
    CHECK(exposure_writes == writes);
  }
  // A different camera within a running session restores the normal track rate too.
  active = true;
  { PosedView view(base, director, "view"); }
  Store32(base + camera, 0);
  { PosedView view(base, director, "view"); }
  CHECK(exposure == 1 && cull_scale == 1);
  // Build the actual view-zero chain without allocating an entire guest address space.
  active = false;
  constexpr uint32_t root = 0x104000, world = 0x105000, split = 0x106000;
  rex::memory::view_root_address = FORZA_ADDR(0x832DF024);
  Store32(base, root);
  Store32(base + root + 4, root + 16);
  Store32(base + root + 20, root + 32);
  Store32(base + root + 32 + 252, director);
  Store32(base + split + 8, director);
  forza::camera::camera_world = world;
  auto* matrix = base + director + kViewMatrix;
  for (int i = 0; i < 16; ++i) PutFloat(matrix + i * 4, i % 5 ? 0.f : 1.f);
  auto submit = [&] { PosedView view(base, director, "view"); };
  auto route = [](uint16_t buttons) {
    int16_t sticks[4]{};
    forza::drone::Pad().Route(buttons, sticks);
    return buttons;
  };
  constexpr uint16_t chord = 0xc0, movement = 0x430f;
  CHECK(route(chord | movement) == (chord | movement));  // Default off.
  creator_camera = true;
  submit();
  CHECK(route(0x20) == 0x20);  // Back still opens the map.
  // The first fresh click after dismissal can precede the first live view.
  auto& controller = forza::replay::ReplayController();
  controller.BindPauseMenu(11);
  submit();
  controller.UnbindPauseMenu(11);
  CHECK(route(chord) == 0);
  submit();
  // A second pause between views cannot turn this held click into another one.
  controller.BindPauseMenu(12);
  controller.UnbindPauseMenu(12);
  CHECK(route(chord) == 0);
  submit();
  CHECK(route(movement | 0x30) == 0x30);
  route(0);
  submit();
  // The live view turns while the detached one stays fixed. Only the former feeds the map.
  PutFloat(matrix + 8, 1.f);
  PutFloat(matrix + 40, 0.f);
  { PosedView view(base, director, "view"); CHECK(LoadFloat(base, director + kViewMatrix + 40) == 1); }
  forza_minimap_camera = true;
  PPCContext ctx{};
  ctx.r3.u32 = split;
  sub_825A9D20(ctx, base);
  auto heading = forza::minimap::heading.Read(world, forza::minimap::NowMs());
  CHECK(heading && heading->x == 1 && heading->z == 0);
  CHECK(route(chord) == 0);
  submit();
  CHECK(route(movement) == movement);
  route(0);
  submit();
  keys.toggle = true;
  submit();
  CHECK(route(movement) == 0);  // Keyboard detach also captures camera controls.
  for (int blocked = 0; blocked < 4; ++blocked) {
    mnk_mode = blocked == 0;
    online = blocked == 1;
    activity = blocked == 2 ? 2u : 1u;  // Race.
    vr_head_pose_test = blocked == 3;
    submit();
    CHECK(route(chord | movement) == (chord | movement));
  }
  vr_head_pose_test = false;
  submit();
  CHECK(route(movement) == movement);  // A held toggle cannot detach on re-entry.
  keys.toggle = false;
  submit();
  keys.toggle = true;
  submit();
  CHECK(route(movement) == 0);
  creator_camera = false;
  submit();
  CHECK(route(chord | movement) == (chord | movement));  // No stale capture after disable.
  std::puts("camera transitions, free-roam guards, pad ownership and minimap pass");
}
