// Actual camera hook: flat/menu/session-loss transitions, without guest code or a headset.
bool mnk_mode = false;
#define REXCVAR_QUERY(type, name) name
#include "../../src/hooks/vr_head_pose.cpp"
#include <cstdio>
#include <vector>
bool vr_cull_scale = true;
bool forza_minimap_camera = false;
bool active = false, online = false, replay_visible = false;
uint32_t activity = 1;
forza::drone::Controls keys;
namespace forza {
drone::Controls drone::Keyboard() { return keys; }
void ReplayHud(bool visible, bool, double, double, double) { replay_visible = visible; }
bool NetworkOn() { return online; }
bool LiveLocalActivity(uint32_t& presence, uint32_t& region) {
  presence = activity; region = 0;
  return true;
}
std::optional<LiveSessionView> LiveCurrentSession() { return std::nullopt; }
}
float exposure = 1;
int exposure_writes = 0;
namespace forza::drone {
bool allowed = true;
void (*during_check)() = nullptr;
bool Allowed() {
  if (during_check) during_check();
  return allowed;
}
}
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
  {
    using namespace forza::drone;
    float view[16]{};
    for (int i = 0; i < 16; i += 5) PutFloat(base + director + kViewMatrix + i * 4, 1);
    photo.CameraScreen(0);  // ordinary Photo Mode must not arm the drone
    int16_t sticks[4]{17, -29, 18000, -24000};
    auto route = [&](uint16_t buttons) {
      photo.Route(buttons, sticks);
      return buttons;
    };
    constexpr uint16_t rs = 0x80, movement = 0x430f, back = 0x20;
    CHECK(!photo.Open() && route(rs | movement) == (rs | movement));
    CHECK(sticks[2] == 18000 && sticks[3] == -24000);
    photo.Request();
    CHECK(!DroneView(base, director, true, view));
    photo.CameraScreen(0);
    CHECK(DroneView(base, director, true, view));
    CHECK(photo.Flying() && !forza::replay::CameraEnabled());
    CHECK(route(rs | movement | back) == back);
    CHECK(sticks[0] == 17 && sticks[1] == -29 && !sticks[2] && !sticks[3]);
    Controls sampled;
    photo.AddTo(sampled);
    CHECK(sampled.photo_swap && !sampled.toggle && sampled.forward && sampled.boost &&
          sampled.look_right && sampled.look_down);
    // Save and Big Shot hold the same view and return the controls to FH1.
    float held[16];
    photo.CameraScreen(3);
    CHECK(route(rs | movement) == (rs | movement));
    CHECK(DroneView(base, director, true, held) && !std::memcmp(held, view, sizeof(view)));
    photo.CameraScreen(0);
    CHECK(route(rs) == 0);
    CHECK(!DroneView(base, director, true, view) && photo.Open());
    sticks[2] = 18000;
    CHECK(route(rs | movement) == movement && sticks[2] == 18000);
    CHECK(!DroneView(base, director, true, view));  // held RS is one edge
    route(0);
    CHECK(!DroneView(base, director, true, view));
    CHECK(route(rs) == 0);
    CHECK(DroneView(base, director, true, view));
    route(0);
    CHECK(DroneView(base, director, true, view));
    keys.photo_swap = true;
    CHECK(!DroneView(base, director, true, view) && photo.Open());
    keys.photo_swap = false;
    photo.Close();
    CHECK(!DroneView(base, director, true, view));
    photo.Request();
    allowed = false;
    { PosedView posed(base, director, "view"); }
    CHECK(!photo.Open());
    allowed = true;
    photo.Request();
    photo.CameraScreen(0);
    CHECK(photo.Advance(false));
    // VR or online can take ownership before another view or UI update.
    allowed = false;
    sticks[2] = 18000;
    CHECK(route(0xc0 | movement) == (0xc0 | movement));
    CHECK(sticks[2] == 18000 && !photo.Open());
    allowed = true;
    // The session lookup can wait while the UI or presentation changes pad ownership.
    photo.Request();
    photo.CameraScreen(0);
    CHECK(photo.Advance(false));
    during_check = [] { photo.CameraScreen(3); };
    CHECK(route(rs | movement) == (rs | movement) && sticks[2] == 18000);
    photo.CameraScreen(0);
    during_check = [] { photo.Advance(true); };
    CHECK(route(rs | movement) == movement && sticks[2] == 18000);
    during_check = [] { photo.Close(); };
    CHECK(route(rs | movement) == (rs | movement));
    during_check = nullptr;
    Controls cleared;
    photo.AddTo(cleared);
    CHECK(!cleared.photo_swap && !cleared.forward);
    // Translation cannot escape the radius, but yaw still takes effect.
    float edge[16]{};
    edge[0] = edge[5] = edge[10] = edge[15] = 1;
    edge[12] = -200;
    float origin[3]{}, eye[3];
    HeadPose step{};
    step.x = 1;
    step.yaw = 10;
    DroneStep(edge, origin, step);
    forza::replay::Eye(edge, eye);
    CHECK(std::abs(eye[0] - 200) < .001f && edge[0] < 1);
  }
  { PosedView view(base, director, "view"); }
  CHECK(exposure_writes == 0 && cull_scale == 1);
  // Cockpit -> menu/lost session -> cockpit again. Frustum calls must not clear the pose.
  for (int transition = 0; transition < 2; ++transition) {
    active = true;
    forza::drone::photo.Request();
    { PosedView view(base, director, "view"); }
    CHECK(!forza::drone::photo.Open());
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
  // The tile works with Creator Camera disabled. The stock matrix is restored
  // after each call, and the frustum uses the presented view without advancing.
  auto& visit = forza::drone::photo;
  visit.Request();
  visit.CameraScreen(0);
  uint8_t stock[64], shown[64];
  std::memcpy(stock, matrix, sizeof(stock));
  { PosedView view(base, director, "view"); std::memcpy(shown, matrix, sizeof(shown)); }
  CHECK(visit.Flying() && std::memcmp(stock, shown, sizeof(stock)) != 0);
  CHECK(!std::memcmp(stock, matrix, sizeof(stock)));
  { PosedView view(base, director, "frustum"); CHECK(!std::memcmp(shown, matrix, sizeof(shown))); }
  keys.photo_swap = true;
  submit();
  CHECK(visit.Open() && !visit.Flying() && !forza::replay::CameraEnabled());
  keys.photo_swap = false;
  submit();
  keys.photo_swap = true;
  submit();
  CHECK(visit.Flying());  // Switching back works without the Creator Camera opt-in.
  keys.photo_swap = false;
  visit.Close();
  CHECK(!std::memcmp(stock, matrix, sizeof(stock)) && !forza::drone::Pad().Enabled());

  // Pause and enter Drone Mode without showing an intervening paused view.
  creator_camera = true;
  replay_visible = true;
  forza::replay::ReplayController().BindPauseMenu(20);
  visit.Request();
  visit.CameraScreen(0);
  submit();
  CHECK(visit.Flying() && !replay_visible);
  visit.Close();
  forza::replay::ReplayController().UnbindPauseMenu(20);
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
  // Resuming the world also ends a tile visit if the pause menu was skipped.
  visit.Request();
  visit.CameraScreen(0);
  submit();
  CHECK(visit.Flying());
  for (uint64_t ms : {1, 301, 601}) forza::telemetry::Player().Frame(ms, {.stepped = true});
  submit();
  CHECK(!visit.Open() && route(chord | movement) == (chord | movement));
  std::puts("camera transitions, photo visits, free-roam guards, pad ownership and minimap pass");
}
