// forza - the head pose on the in-car camera (#333, docs/vr.md): from the headset in the VR
// cockpit mode (src/platform/xr.h), or a test pose without a headset (vr_head_pose_test). Off
// unless one of them is on; normal play never reaches the code below that check.
//
// The camera system: each split-screen view (CSplitView, manager + 244 + 172 * n; the
// manager is *(*(*0x832DF024 + 4) + 4)) points at +8 to its player's camera director. The
// director holds the active camera at +20 (CCamDriver is the in-car view with the driver's
// hands, CCamCockpit is not used by the player), the camera's world position at +176, and
// the view matrix the game derived for this frame at +240 (row-vector, world to camera)
// with the vertical FOV at +304. Two functions read that matrix through its accessor
// sub_8284EF88, and nothing else calls the accessor:
//   sub_825A9D20 (view, ...)  hands the matrix, FOV, aspect and clip planes to the view's
//                             presentation camera (CSplitView + 40, a deferred
//                             IPresentationCamera: SetViewTransform is vtable +168) and the
//                             same set again to sub_82DBADC0 (the render-side view state);
//   sub_829A4860 (?, out)     builds view 0's frustum for something game-side
//                             (sub_823EAED0; posing it or not changes nothing visible).
// Both run on the main loop thread right after the director update (sub_82858288), from
// CSplitView::Update (sub_825AA1B0) and the world update (sub_823E3218).
// Both hooks put the posed matrix in place, run the original and put the game's matrix back
// (unless the game wrote a new one meanwhile), so the camera's own state never carries the
// pose and nothing drifts. When camera_audio_listener is on and the free camera is detached,
// PromoView also writes the flown eye into the director's position/forward/up (+176/+208/+224)
// after the director update each frame, so the 3D listener follows the camera. The next
// director update restores the car first; streaming may briefly see the camera pose for the
// rest of that frame (the 200 m clamp keeps the eye near the car).
//
// Pose source (yaw pitch roll in degrees, x y z in metres in camera space: x right, y up,
// z forward; positive yaw looks left, pitch up, roll tilts the head left):
//   FORZA_VR_POSE="yaw,pitch,roll,x,y,z"   a fixed pose from the start (missing values 0)
//   FORZA_VR_POSE_FIFO=<path>             lines "yaw pitch roll x y z" (spaces or commas)
//                                          replace the pose as they arrive (Linux; mkfifo)
//   FORZA_VR_POSE_ALL=1                    every camera, not only the in-car ones
//   FORZA_VR_POSE_SKIP=view|frustum        leave one of the two readers unposed (to see
//                                          what each one feeds); a FIFO line "skip view",
//                                          "skip frustum" or "skip none" changes it
//   FORZA_VR_POSE_TRACE=1                  log the calling thread every 300th call
//   a FIFO line "exposure X"               the VR cockpit's exposure speed from then on (a test aid)
//   a FIFO line "cull 0" or "cull 1"       the VR cockpit's size cull scale off or on (a test aid)
//   a FIFO line "stereo 0" or "stereo 1"   VR true stereo off (one picture) or as set (a test aid)
//   a FIFO line "framewait 0" or "... 1"   vr_frame_wait off or as set (a test aid)
//   a FIFO line "recenter"                 recentre the VR view, as the Home key (a test aid: a headset
//                                          lying still can relocalise after its display wakes)
//   a FIFO line "parallax 0|1|2"           vr_cockpit_parallax off, on, or on with the game's own eye
//                                          position for the shading (a test aid; vr_cockpit_space.cpp)
//
// In the VR cockpit, vr_head_pose_test's pose (env or FIFO) is added to the headset's for the game's
// camera only (xr.cpp CockpitView): a scripted look-around through the real runtime with the
// headset still. FIFO test commands there: "cull 0|1" (vr_cull_scale), "exposure X"
// (vr_exposure_speed).
//
// VR cockpit mode: the view hook asks the OpenXR thread for the predicted head pose and the
// field of view to draw with (the headset's plus a margin, written into the director's FOV at
// +304 for both readers like the matrix) and remembers the posed matrix with a frame tag; the
// render-side camera's SetViewTransform (sub_823EB7A0, CPresentationCamera: the matrix lands at
// +16) finds the tag again on the render thread, and VdSwap puts it into the swap packet
// (debug/frame_dump.cpp) so the OpenXR thread knows which pose each picture was drawn with.
#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/camera_fov.h"
#include "../platform/camera_listener.h"
#include "../platform/minimap_heading.h"
#include "../platform/vr_head_pose_math.h"
#include "../platform/world_detail.h"
#include "../platform/xr.h"
#include "../platform/xr_math.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
REXCVAR_DECLARE(bool, forza_minimap_camera);

#include "../platform/challenge_hud.h"
#include "../platform/creator_replay.h"
#include "../platform/creator_replay_camera.h"
#include "../platform/drone_camera.h"
#include "../platform/drone_hud.h"
#include "../platform/driving_gate.h"
#include "../platform/online_photo.h"
#ifndef _WIN32
#include <fcntl.h>
#include <sys/syscall.h>
#include <unistd.h>
#endif

REXCVAR_DEFINE_BOOL(creator_camera, false, "Camera", "Enable the F8 free camera for filming");
REXCVAR_DEFINE_BOOL(
    camera_audio_listener, true, "Camera",
    "While the creator camera or drone is detached, place the 3D sound listener at the "
    "camera instead of the car (streaming still follows the car)");
REXCVAR_DEFINE_STRING(
    drone_hide_hud_pass, "", "Camera",
    "Drone Mode in free roam hides these passes while flying (FH1 pass ledger kinds, e.g. "
    "p4+24-26); empty keeps the driving HUD. The pass marks run while it is set");
REXCVAR_DEFINE_BOOL(vr_head_pose_test, false, "VR",
                    "Experimental: apply a test head pose (FORZA_VR_POSE / FORZA_VR_POSE_FIFO) "
                    "to the in-car camera");
REXCVAR_DEFINE_DOUBLE(vr_near_plane_cm, 2.0, "VR",
                      "Cockpit: the near clipping plane of the head-tracked view, cm (the in-car "
                      "camera's own is 10 cm: a head moved toward the door or the roof cut them "
                      "open, which looked like another camera)")
    .range(0.5, 10);
// The eye adaptation measures the whole picture: with the cockpit's 123 x 109 degree view a head
// turn toward a bright window or the dark footwell re-exposed the whole cabin within a fraction of
// a second at 72 fps (docs/vr.md "Version 4"). 0.02: fifty times slower than the track's rate.
REXCVAR_DEFINE_DOUBLE(vr_exposure_speed, 0.02, "VR",
                      "Cockpit: how fast the exposure adapts while the head pose drives the camera, "
                      "as a factor of the game's own rate (1: the game's; smaller: looking at a "
                      "window or the footwell changes the cabin's brightness less)")
    .range(0.001, 1);
REXCVAR_DECLARE(bool, vr_cull_scale);  // src/hooks/vr_culling.cpp
REXCVAR_DEFINE_BOOL(vr_camera_effects, false, "VR",
                    "Cockpit: keep the game's camera physics (shake at speed, G-force lean and "
                    "tilt, the speed field of view) on top of the head pose");

namespace {
using forza::vr::HeadPose;

constexpr uint32_t kViewMatrix = 240;  // director: world-to-camera matrix, 4x4 floats
constexpr uint32_t kFov = 304;  // director: vertical field of view, radians
constexpr uint32_t kActiveCamera = 20;
constexpr uint32_t kDirectorPosition = 176;  // world position (x, y, z, 1)
constexpr uint32_t kDirectorForward = 208;
constexpr uint32_t kDirectorUp = 224;
constexpr uint32_t kRenderCameraMatrix = 16;  // CPresentationCamera: the view matrix
constexpr uint32_t kLookAngle = 280;  // in-car cameras: the right stick's look-around yaw, radians

// The VR cockpit's pose for the frame being built: set by the view hook, reused by the frustum
// hook of the same frame (both on the main loop thread).
struct XrView {
  forza::vr::HeadTransform head;
  float fov = 0;
  float aspect = 0;
  bool valid = false;
};
XrView xr_view;

// The projection aspect of the VR cockpit while a posed view is handed over on this thread (0:
// none): the viewport query (hooks/ultrawide_projection.cpp) answers with it inside the two
// readers, so the presentation camera's projection and the game-side frustum both get it.
thread_local float posed_aspect = 0;
// The near plane (metres) of the VR cockpit while a posed view is handed over on this thread (0:
// the camera's own): the hook on the director's near-plane accessor answers with it.
thread_local float posed_near = 0;
// The size-cull factor for the frames being built (vr_culling.cpp): the in-car camera's own
// vertical field of view (+304) over the posed cockpit view's, as tan^2 of the half-angles.
std::atomic<float> cull_scale{1.0f};
// The view/frustum hooks share the main-loop thread. Remember a modified cockpit view so a
// menu or lost session restores the track's own values even if no new valid view is built.
bool cockpit_adjusted = false;

std::mutex pose_mutex;
HeadPose pose;
std::atomic<bool> pose_set{false};
std::atomic<int> skip_hook{0};  // 0 none, 1 view, 2 frustum
std::atomic<float> exposure_speed_test{0};  // a FIFO's "exposure X" (0: vr_exposure_speed)
std::atomic<int> cull_test{0};  // a FIFO's "cull 1" (1) or "cull 0" (2); 0: vr_cull_scale
std::atomic<bool> stereo_off_test{false};  // a FIFO's "stereo 0" (until "stereo 1")
std::atomic<bool> frame_wait_off_test{false};  // a FIFO's "framewait 0" (until "framewait 1")
int SkipCode(const char* name) {
  return !name ? 0 : std::strcmp(name, "view") == 0 ? 1 : std::strcmp(name, "frustum") == 0 ? 2 : 0;
}

uint32_t Load32(uint8_t* base, uint32_t address) {
  const uint8_t* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
bool Valid(uint32_t address) { return address >= 0x00100000 && address < 0xF0000000; }

bool Parse(const char* text, HeadPose& out) {
  float v[6] = {};
  int n = 0;
  const char* p = text;
  while (n < 6 && *p) {
    char* end = nullptr;
    const float f = std::strtof(p, &end);
    if (end == p) {
      ++p;  // separator
      continue;
    }
    v[n++] = f;
    p = end;
  }
  if (!n) return false;
  out = HeadPose{v[0], v[1], v[2], v[3], v[4], v[5]};
  return true;
}

void SetPose(const HeadPose& p, const char* from) {
  {
    std::lock_guard lock(pose_mutex);
    pose = p;
  }
  pose_set = !p.IsIdentity();
  REXLOG_INFO("VR head pose ({}): yaw {:.1f} pitch {:.1f} roll {:.1f}, offset {:.3f} {:.3f} {:.3f} m",
              from, p.yaw, p.pitch, p.roll, p.x, p.y, p.z);
}

void ReadFifo(std::string path) {
#ifdef _WIN32
  REXLOG_WARN("FORZA_VR_POSE_FIFO is not supported on Windows ({})", path);
#else
  const int fd = open(path.c_str(), O_RDWR);  // O_RDWR: no EOF when a writer goes away
  if (fd < 0) {
    REXLOG_WARN("FORZA_VR_POSE_FIFO: cannot open {}", path);
    return;
  }
  std::string line;
  char c;
  while (read(fd, &c, 1) == 1) {
    if (c != '\n') {
      line += c;
      continue;
    }
    HeadPose p;
    if (line.rfind("cull ", 0) == 0) {  // test aid: "cull 0" / "cull 1" overrides vr_cull_scale
      cull_test = std::atoi(line.c_str() + 5) ? 1 : 2;
      REXLOG_INFO("VR head pose: cull scale {}", cull_test.load() == 1 ? "on" : "off");
    } else if (line.rfind("stereo ", 0) == 0) {  // test aid: VR true stereo off / back on
      stereo_off_test = std::atoi(line.c_str() + 7) == 0;
      REXLOG_INFO("VR head pose: stereo {}", stereo_off_test.load() ? "off (test)" : "as set");
    } else if (line.rfind("framewait ", 0) == 0) {  // test aid: vr_frame_wait off / back on
      frame_wait_off_test = std::atoi(line.c_str() + 10) == 0;
      REXLOG_INFO("VR head pose: frame wait {}", frame_wait_off_test.load() ? "off (test)" : "as set");
    } else if (line.rfind("parallax ", 0) == 0) {  // test aid: vr_cockpit_parallax off / on
      forza::xr::SetCockpitParallaxTest(std::atoi(line.c_str() + 9));
      REXLOG_INFO("VR head pose: cockpit parallax {}", std::atoi(line.c_str() + 9));
    } else if (line == "recenter") {  // test aid: as the recentre key
      forza::xr::Recenter();
      REXLOG_INFO("VR head pose: recentre");
    } else if (line.rfind("exposure ", 0) == 0) {  // test aid: vr_exposure_speed from now on
      exposure_speed_test = std::strtof(line.c_str() + 9, nullptr);
      REXLOG_INFO("VR head pose: exposure speed {}", exposure_speed_test.load());
    } else if (line.rfind("skip ", 0) == 0) {
      skip_hook = SkipCode(line.c_str() + 5);
      REXLOG_INFO("VR head pose: skip {}", line.c_str() + 5);
    } else if (Parse(line.c_str(), p)) {
      SetPose(p, "fifo");
    }
    line.clear();
  }
#endif
}

void InitOnce() {
  static std::once_flag once;
  std::call_once(once, [] {
    HeadPose p;
    if (const char* text = std::getenv("FORZA_VR_POSE"); text && Parse(text, p)) SetPose(p, "env");
    skip_hook = SkipCode(std::getenv("FORZA_VR_POSE_SKIP"));
    if (const char* fifo = std::getenv("FORZA_VR_POSE_FIFO"); fifo && *fifo)
      std::thread(ReadFifo, std::string(fifo)).detach();
    REXLOG_INFO("VR head pose test on: {}", std::getenv("FORZA_VR_POSE_ALL") ? "every camera"
                                                                             : "in-car cameras");
  });
}

bool InCarVtable(uint32_t vtable) {
  return vtable == FORZA_ADDR(0x82075DD4)     // Camera::CCamDriver (the cockpit view)
         || vtable == FORZA_ADDR(0x82075CD4);  // Camera::CCamCockpit
}

bool InCar(uint8_t* base, uint32_t camera, bool xr) {
  static const bool all = std::getenv("FORZA_VR_POSE_ALL") != nullptr;
  if (all && !xr) return true;
  return InCarVtable(Load32(base, camera));
}

// The camera classes a player meets (vtables from their RTTI), for vr_trace.
const char* CameraName(uint32_t vtable) {
  struct Known {
    uint32_t vtable;
    const char* name;
  };
  static const Known known[] = {
      {FORZA_ADDR(0x82075DD4), "CCamDriver"},     {FORZA_ADDR(0x82075CD4), "CCamCockpit"},
      {FORZA_ADDR(0x82075D54), "CCamHood"},       {FORZA_ADDR(0x82075E54), "CCamBumperHigh"},
      {FORZA_ADDR(0x820755AC), "CCamFollowLow"},  {FORZA_ADDR(0x8207562C), "CCamFollowHigh"},
      {FORZA_ADDR(0x8207552C), "CCamFollow"},     {FORZA_ADDR(0x82075FD4), "CCamRearView"},
      {FORZA_ADDR(0x82075ED4), "CCamWheel"},      {FORZA_ADDR(0x82075F54), "CCamSide"},
      {FORZA_ADDR(0x82075444), "CBlendCamera"},
  };
  for (const Known& k : known)
    if (k.vtable == vtable) return k.name;
  return "?";
}

float LoadFloat(uint8_t* base, uint32_t address) {
  const uint32_t bits = Load32(base, address);
  float f;
  std::memcpy(&f, &bits, 4);
  return f;
}

// Whether the head pose replaces the game's camera physics on `camera` this frame: the VR
// cockpit (unless vr_camera_effects), or the test pose while it is set.
bool PoseOwnsCamera(uint8_t* base, uint32_t camera) {
  if (!Valid(camera)) return false;
  if (forza::xr::CockpitActive()) return !REXCVAR_GET(vr_camera_effects) && InCar(base, camera, true);
  return REXCVAR_GET(vr_head_pose_test) && pose_set && InCar(base, camera, false);
}

// FORZA_VR_POSE_TRACE=1: which thread calls each hook, every 300th call.
void Trace(const char* hook, uint32_t director) {
  static const bool on = std::getenv("FORZA_VR_POSE_TRACE") != nullptr;
  if (!on) return;
  static std::atomic<uint32_t> calls{0};
  if (calls++ % 300) return;
#ifdef _WIN32
  const long tid = 0;
#else
  const long tid = long(syscall(SYS_gettid));
#endif
  REXLOG_INFO("VR head pose trace: {} director {:08X} thread {}", hook, director, tid);
}

void PutFloat(uint8_t* q, float f) {
  uint32_t bits;
  std::memcpy(&bits, &f, 4);
  q[0] = uint8_t(bits >> 24), q[1] = uint8_t(bits >> 16), q[2] = uint8_t(bits >> 8), q[3] = uint8_t(bits);
}

}  // namespace

bool forza::replay::CameraEnabled() {
  static const bool enabled = [] {
    const char* setting = std::getenv("FORZA_PROMO_CAMERA");
    return setting && std::strcmp(setting, "1") == 0;
  }();
  return enabled || REXCVAR_GET(creator_camera) || forza::drone::Active() ||
         forza::drone::Pending() || forza::drone::TestWants() ||
         forza::drone::TestPhotoWants();
}

namespace {
uint32_t FirstViewDirector(uint8_t* base);

// Optional scripted camera input for headless gameplay tests, like FORZA_AUTOPRESS
// for the player's controller. Read once per presentation only when explicitly set.
unsigned ReplayTestKeys() {
  static const char* path = std::getenv("FORZA_REPLAY_TEST_INPUT");
  unsigned mask = 0;
  if (path && *path) {
    if (auto* f = std::fopen(path, "r")) {
      if (std::fscanf(f, "%u", &mask) != 1 || mask > 255) mask = 0;
      std::fclose(f);
    }
  }
  return mask;
}

// Both director readers run on the main loop. Advance only on presentation.
bool PromoView(PPCContext& ctx, uint8_t* base, uint32_t director, bool advance, float (&view)[16]) {
  using Clock = std::chrono::steady_clock;
  static thread_local uint32_t owner = 0;
  static thread_local bool active = false, was_down = false;
  static thread_local Clock::time_point previous;
  static thread_local float saved[16];
  static thread_local bool replaying = false, replay_down = false, pause_down = false, seeking = false;
  static thread_local bool orbiting = false;
  static thread_local bool home_down = false;
  static thread_local float previous_target[3]{};
  static thread_local float start_eye[3]{};
  static thread_local float previous_eye[3]{};
  // Streaming follows the game camera, so the drone stays within sight of the car.
  constexpr float kDroneRadius = 200.f;
  if (!Valid(director) || director != FirstViewDirector(base)) return false;
  if (advance) {
    const unsigned test_keys = ReplayTestKeys();
    auto key = [test_keys](int vk) {
      if (test_keys) {
        constexpr int keys[] = {int(rex::ui::VirtualKey::kF6), int(rex::ui::VirtualKey::kF7),
                                int(rex::ui::VirtualKey::kOem4), int(rex::ui::VirtualKey::kOem6),
                                int(rex::ui::VirtualKey::kHome), int(rex::ui::VirtualKey::kMenu),
                                int(rex::ui::VirtualKey::kLeft), int(rex::ui::VirtualKey::kRight)};
        for (unsigned i = 0; i < 8; ++i)
          if (vk == keys[i] && (test_keys & (1u << i))) return true;
      }
      return forza::drone::Held(vk);
    };
    // FORZA_DRONE=1: detach once, when the player is driving (not in the frontend).
    static thread_local bool test_done = false;
    if (!test_done && forza::drone::TestWants() &&
        forza::telemetry::Player().State() == forza::telemetry::Drive::kDriving) {
      forza::drone::RequestActivate();
      test_done = true;
    }
    const auto now = Clock::now();
    const double elapsed = previous == Clock::time_point{} ? 0. :
        std::chrono::duration<double>(now - previous).count();
    const double dt = std::min(elapsed, 0.1);
    previous = now;
    if (owner != director) active = false;
    owner = director;
    // Drone Mode starts in Photo Mode: fly its camera once photo mode is up.
    static thread_local bool from_photo = false;
    if (forza::drone::PhotoStartPending() && forza::online_photo::PhotoActive()) {
      forza::drone::ClearPhotoStart();
      forza::drone::RequestActivate();
      from_photo = true;
      REXLOG_INFO("Drone Mode: photo mode up, activating");
    }
    // The pause menu owns the pad and the keys while it is open. In Photo Mode,
    // the right stick click switches between the photo camera and the drone
    // (Back is photo mode's own exit).
    const bool photo = forza::online_photo::PhotoActive();
    const bool down = photo ? key(int(rex::ui::VirtualKey::kT))
                            : forza::telemetry::InGameplay() &&
                                  key(int(rex::ui::VirtualKey::kF8));
    const bool replay_key = key(int(rex::ui::VirtualKey::kF6));
    const bool pause_key = key(int(rex::ui::VirtualKey::kF7));
    const double seek = 5 * std::min(elapsed, 0.5) *
        (key(int(rex::ui::VirtualKey::kOem6)) - key(int(rex::ui::VirtualKey::kOem4)));
    const bool pause_pressed = pause_key && !pause_down;
    const bool home_key = key(int(rex::ui::VirtualKey::kHome));
    const auto replay = forza::replay::UpdatePlayback(replay_key && !replay_down,
        pause_pressed, seek, elapsed, home_key && !home_down);
    home_down = home_key;
    if (replay.at_jump)
      REXLOG_INFO("Creator replay: paused at airborne apex ({:.2f}, {:.2f}, {:.2f}) {:.2f}s back",
                  replay.pose[12], replay.pose[13], replay.pose[14], replay.age);
    if (replay_key && !replay_down && !replaying && !replay.active)
      REXLOG_INFO("Creator replay: no recorded player car in offline free roam yet");
    replay_down = replay_key;
    pause_down = pause_key;
    const int request = forza::drone::TakeRequest();
    if (request || replaying != replay.active || (!replay.active && down && !was_down)) {
      active = request ? request == 1 : replaying != replay.active ? replay.active : !active;
      REXLOG_INFO("Promo camera: {}", active ? "detached" : "following");
      // The switch's hint, in FH1's own notice control.
      if (photo && !replay.active)
        forza::ChallengeHudShow(active ? "DRONE MODE" : "PHOTO MODE",
                                active ? "RS: PHOTO MODE" : "RS: DRONE MODE", 2.0, false);
      // Leaving Photo Mode (B) leaves Drone Mode too: the car camera comes back.
      if (from_photo && active && !photo) {
        active = false;
        from_photo = false;
        REXLOG_INFO("Promo camera: following (photo mode closed)");
      }
      if (active) {
        for (int i = 0; i < 16; ++i) saved[i] = LoadFloat(base, director + kViewMatrix + 4 * i);
        forza::replay::Eye(saved, start_eye);
        std::copy_n(start_eye, 3, previous_eye);
      }
    }
    const float* target = replay.pose + 12;
    if (replay.active) {
      if (replaying) forza::replay::Track(saved, previous_target, target);
      std::copy_n(target, 3, previous_target);
    }
    if (replay.active && !replaying)
      REXLOG_INFO("Creator replay: paused at latest pose ({:.2f} seconds captured)", replay.duration);
    else if (!replay.active && replaying)
      REXLOG_INFO("Creator replay: live");
    if (replay.active && seeking && !seek)
      REXLOG_INFO("Creator replay: scrubbed to ({:.2f}, {:.2f}, {:.2f}), {:.2f}s back",
                  target[0], target[1], target[2], replay.age);
    if (replay.active && pause_pressed)
      REXLOG_INFO("Creator replay: {} at {:.2f}s back", replay.paused ? "paused" : "playing", replay.age);
    seeking = replay.active && seek != 0;
    replaying = replay.active;
    was_down = down;
    if (active) {
      const float move = float(dt) * (key(int(rex::ui::VirtualKey::kShift)) ? 15.f : 3.f);
      const float turn = float(dt) * 35.f;
      HeadPose step{};
      step.x = move * (key(int(rex::ui::VirtualKey::kL)) - key(int(rex::ui::VirtualKey::kJ)));
      step.z = move * (key(int(rex::ui::VirtualKey::kI)) - key(int(rex::ui::VirtualKey::kK)));
      step.y = move * (key(int(rex::ui::VirtualKey::kO)) - key(int(rex::ui::VirtualKey::kU)));
      step.yaw = turn * (key(int(rex::ui::VirtualKey::kLeft)) - key(int(rex::ui::VirtualKey::kRight)));
      step.pitch = turn * (key(int(rex::ui::VirtualKey::kUp)) - key(int(rex::ui::VirtualKey::kDown)));
      if (!replay.active) {
        // A drone hovers instead of standing still: a subtle sway, never a jolt.
        static thread_local float seconds = 0;
        seconds += float(dt);
        step.x += 0.006f * std::sin(seconds * 0.7f + 1.0f);
        step.y += 0.006f * std::sin(seconds * 1.3f);
        step.yaw += 0.03f * std::sin(seconds * 0.5f);
        step.pitch += 0.02f * std::sin(seconds * 0.8f + 2.0f);
      }
      const bool orbit =
          replay.active && key(int(rex::ui::VirtualKey::kMenu)) && (step.yaw || step.pitch);
      if (orbit) {
        constexpr float radians = 0.01745329252f;
        forza::replay::Orbit(saved, target, step.yaw * radians, step.pitch * radians);
        step.yaw = step.pitch = 0;
      }
      if (orbiting && !orbit && replay.active)
        REXLOG_INFO("Creator replay: orbit ended around ({:.2f}, {:.2f}, {:.2f}) at {:.2f}s back",
                    target[0], target[1], target[2], replay.age);
      orbiting = orbit;
      if (!step.IsIdentity()) {
        const auto transform = forza::vr::ToTransform(step);
        if (replay.active) {
          forza::vr::ApplyHeadTransform(saved, transform);
        } else {
          float candidate[16];
          std::copy_n(saved, 16, candidate);
          forza::vr::ApplyHeadTransform(candidate, transform);
          float eye[3];
          forza::replay::Eye(candidate, eye);
          if (forza::replay::Distance(eye, start_eye) <= kDroneRadius)
            std::copy_n(candidate, 16, saved);
        }
      }
      float eye[3], right[3], up[3], forward[3];
      forza::replay::Eye(saved, eye);
      forza::replay::Axes(saved, right, up, forward);
      (void)right;
      float velocity[3] = {};
      if (dt > 0) {
        for (int i = 0; i < 3; ++i) velocity[i] = (eye[i] - previous_eye[i]) / float(dt);
      }
      const float speed = dt > 0 ? forza::replay::Distance(eye, previous_eye) / float(dt) : 0;
      std::copy_n(eye, 3, previous_eye);
      forza::drone::SetTelemetry({eye[1] - start_eye[1],
                                  forza::replay::Distance(eye, start_eye), speed});
      if (REXCVAR_GET(camera_audio_listener)) {
        forza::camera_listener::Publish(eye, forward, up, velocity);
        // Director update (82908710) just wrote the car into +176/+208/+224. Overlay the
        // flown eye for the rest of the frame so the listener (and anything else that reads
        // those fields after CSplitView::Update) hears the camera. Next frame's director
        // update puts the car back first; we overwrite again while detached. sub_825AA358
        // (82622558) also posts message id 7 from these fields, but that path is rare in
        // free roam — the per-frame write is what matters.
        for (int i = 0; i < 3; ++i) {
          PutFloat(forza::GuestPtr(base, director + kDirectorPosition + 4 * i), eye[i]);
          PutFloat(forza::GuestPtr(base, director + kDirectorForward + 4 * i), forward[i]);
          PutFloat(forza::GuestPtr(base, director + kDirectorUp + 4 * i), up[i]);
        }
        PutFloat(forza::GuestPtr(base, director + kDirectorPosition + 12), 1.f);
        static const bool trace = std::getenv("FORZA_CAMERA_LISTENER_TRACE") != nullptr;
        if (trace) {
          static std::atomic<uint32_t> samples{0};
          if (samples.fetch_add(1, std::memory_order_relaxed) % 60 == 0) {
            REXLOG_INFO(
                "Camera listener: eye {:.2f} {:.2f} {:.2f} (start {:.2f} {:.2f} {:.2f}), "
                "velocity {:.2f} {:.2f} {:.2f}, distance {:.1f}",
                eye[0], eye[1], eye[2], start_eye[0], start_eye[1], start_eye[2], velocity[0],
                velocity[1], velocity[2], forza::replay::Distance(eye, start_eye));
          }
        }
      } else {
        forza::camera_listener::Clear();
      }
    } else {
      forza::camera_listener::Clear();
    }
    forza::drone_hud::Request(active && !replay.active);
    forza::drone::SetActive(active && !replay.active);
    // Free-roam drone: hide the driving HUD while flying (an opt-in pass deletion, so the
    // game's pass marks run from launch). Photo Mode keeps its own UI.
    static thread_local bool skip_applied = false;
    static thread_local std::string skip_saved;
    const std::string hide = REXCVAR_GET(drone_hide_hud_pass);
    if (active && !photo && !hide.empty()) {
      if (!skip_applied) {
        skip_saved = rex::cvar::GetFlagByName("fh1_skip_pass");
        rex::cvar::SetFlagByName("fh1_skip_pass", hide);
        skip_applied = true;
      }
    } else if (skip_applied) {
      rex::cvar::SetFlagByName("fh1_skip_pass", skip_saved);
      skip_applied = false;
    }
  }
  if (!active || owner != director) return false;
  std::memcpy(view, saved, sizeof(saved));
  return true;
}

// Swaps the posed view matrix (and in the VR cockpit the field of view and the projection
// aspect) into the director for the length of one guest call.
class PosedView {
 public:
  PosedView(PPCContext& ctx, uint8_t* base, uint32_t director, const char* hook) {
    const bool xr = forza::xr::CockpitActive();
    const bool view_hook = std::strcmp(hook, "view") == 0;
    const bool trace = view_hook && forza::xr::Tracing();
    if (forza::replay::CameraEnabled() && !xr && !REXCVAR_GET(vr_head_pose_test)) {
      float view[16];
      if (PromoView(ctx, base, director, view_hook, view)) {
        matrix_ = forza::GuestPtr(base, director + kViewMatrix);
        std::memcpy(original_, matrix_, sizeof(original_));
        for (int i = 0; i < 16; ++i) PutFloat(posed_ + 4 * i, view[i]);
        std::memcpy(matrix_, posed_, sizeof(posed_));
        previous_aspect_ = posed_aspect;
        previous_near_ = posed_near;
        return;
      }
    }
    if (!xr && cockpit_adjusted) {
      forza::world_detail::ScaleExposureAdaptation(base, 1.0f);
      cull_scale = 1.0f;
      xr_view.valid = false;
      cockpit_adjusted = false;
    }
    if (!xr && !trace && !REXCVAR_GET(vr_head_pose_test)) return;
    uint32_t camera = 0;
    const bool posed = Pose(base, director, hook, xr, view_hook, camera);
    // The VR cockpit's slower eye adaptation, while the head pose drives the camera; the track's
    // own rate otherwise (other cameras, menus).
    if (xr && view_hook && Valid(director)) {
      const float test_speed = exposure_speed_test.load(std::memory_order_relaxed);
      const float speed = test_speed > 0 ? test_speed : float(REXCVAR_GET(vr_exposure_speed));
      forza::world_detail::ScaleExposureAdaptation(base, posed ? speed : 1.0f);
      cockpit_adjusted = posed;
      if (!posed) cull_scale = 1.0f;
    }
    if (trace && Valid(director)) {  // view 1 of single player has no director
      const uint32_t vtable = Valid(camera) ? Load32(base, camera) : 0;
      forza::xr::NoteView(vtable, Valid(camera) ? CameraName(vtable) : "none",
                          InCarVtable(vtable) ? LoadFloat(base, camera + kLookAngle) : 0.0f, posed);
    }
  }
  ~PosedView() {
    // The game may have computed the next view meanwhile (another thread): keep that one.
    if (matrix_ && std::memcmp(matrix_, posed_, sizeof(posed_)) == 0)
      std::memcpy(matrix_, original_, sizeof(original_));
    if (fov_ && std::memcmp(fov_, posed_fov_, 4) == 0) std::memcpy(fov_, original_fov_, 4);
    if (matrix_) {
      posed_aspect = previous_aspect_;
      posed_near = previous_near_;
    }
  }
  PosedView(const PosedView&) = delete;
  PosedView& operator=(const PosedView&) = delete;

 private:
  bool Pose(uint8_t* base, uint32_t director, const char* hook, bool xr, bool view_hook, uint32_t& camera) {
    if (xr && view_hook) xr_view.valid = false;
    forza::vr::HeadTransform head;
    float fov = 0, aspect = 0;
    uint32_t tag = 0;
    if (!Valid(director)) return false;
    camera = Load32(base, director + kActiveCamera);
    if (!xr) {
      if (!REXCVAR_GET(vr_head_pose_test)) return false;
      InitOnce();
      Trace(hook, director);
      if (skip_hook && skip_hook == SkipCode(hook)) return false;
      if (!pose_set) return false;
    }
    if (!Valid(camera) || !InCar(base, camera, xr)) return false;
    if (xr) {
      if (view_hook) {
        if (!forza::xr::CockpitView(head, fov, aspect, tag)) return false;
        xr_view = {head, fov, aspect, true};
      } else {
        if (!xr_view.valid) return false;
        head = xr_view.head;
        fov = xr_view.fov;
        aspect = xr_view.aspect;
      }
    } else {
      std::lock_guard lock(pose_mutex);
      head = forza::vr::ToTransform(pose);
    }
    matrix_ = forza::GuestPtr(base, director + kViewMatrix);
    std::memcpy(original_, matrix_, sizeof(original_));
    float view[16];
    for (int i = 0; i < 16; ++i) {
      const uint8_t* q = original_ + 4 * i;
      const uint32_t bits = uint32_t(q[0]) << 24 | uint32_t(q[1]) << 16 | uint32_t(q[2]) << 8 | q[3];
      std::memcpy(&view[i], &bits, 4);
    }
    forza::vr::ApplyHeadTransform(view, head);
    for (int i = 0; i < 16; ++i) PutFloat(posed_ + 4 * i, view[i]);
    if (tag) forza::xr::RememberPosedView(tag, posed_);
    std::memcpy(matrix_, posed_, sizeof(posed_));
    if (fov > 0) {
      fov_ = forza::GuestPtr(base, director + kFov);
      std::memcpy(original_fov_, fov_, 4);
      if (view_hook && aspect > 0) {
        // The cull record's k is 3 tan^2 of the vertical half-angle (measured: 5.896 at the
        // cockpit's 109 degrees, 3 for the cube map's 90), so the in-car camera's own k is this
        // fraction of the cockpit's.
        const float own = LoadFloat(base, director + kFov);
        if (own > 0.1f && own < 3.0f) cull_scale = forza::xr::CullScale(own, fov);
      }
      PutFloat(posed_fov_, fov);
      std::memcpy(fov_, posed_fov_, 4);
    }
    previous_aspect_ = posed_aspect;
    if (aspect > 0) posed_aspect = aspect;
    previous_near_ = posed_near;
    if (xr) posed_near = float(REXCVAR_GET(vr_near_plane_cm)) / 100.0f;
    static std::atomic<bool> logged{false};
    if (!logged.exchange(true))
      REXLOG_INFO("VR head pose: first posed view (director {:08X}, camera {:08X}, {})", director,
                  camera, xr ? "headset" : "test pose");
    return true;
  }

  uint8_t* matrix_ = nullptr;
  uint8_t original_[64];
  uint8_t posed_[64];
  uint8_t* fov_ = nullptr;
  uint8_t original_fov_[4];
  uint8_t posed_fov_[4];
  float previous_aspect_ = 0;
  float previous_near_ = 0;
};

// View 0's director, found as sub_829A4860 finds it.
uint32_t FirstViewDirector(uint8_t* base) {
  const uint32_t root = Load32(base, FORZA_ADDR(0x832DF024));
  if (!Valid(root)) return 0;
  const uint32_t holder = Load32(base, root + 4);
  if (!Valid(holder)) return 0;
  const uint32_t manager = Load32(base, holder + 4);
  if (!Valid(manager)) return 0;
  return Load32(base, manager + 244 + 8);
}

}  // namespace

namespace forza::xr {
float PosedViewAspect() { return posed_aspect; }
float CullScale() {
  const int test = cull_test.load(std::memory_order_relaxed);
  const bool on = test ? test == 1 : REXCVAR_GET(vr_cull_scale);
  return on ? cull_scale.load(std::memory_order_relaxed) : 1.0f;
}

bool StereoOffTest() { return stereo_off_test.load(std::memory_order_relaxed); }
bool FrameWaitOffTest() { return frame_wait_off_test.load(std::memory_order_relaxed); }

bool TestPoseOffset(HeadPose& offset) {
  if (!REXCVAR_GET(vr_head_pose_test)) return false;
  InitOnce();
  if (!pose_set) return false;
  std::lock_guard lock(pose_mutex);
  offset = pose;
  return true;
}
}  // namespace forza::xr

// The camera physics step: sub_82853DD0 (camera, view matrix in/out, FOV in/out, position out),
// called once a frame by the director's step sub_82855070 after the active camera built its own
// view (CCamDriver: the driver's eye on the car body, looking along the car turned by the
// look-around angle) and its field of view. It applies what the camera's CameraPhysics.xml
// layers computed this frame (camera + 48 ... + 112): car-space and camera-space yaw/pitch/roll
// offsets and impulses (G-force lean and tilt toward the corner, collision jolts, surface bumps,
// a 1.1 degree constant pitch), car- and camera-space position offsets (head bob, the noise
// layers that shake the view at speed) and a field-of-view offset (8 degrees wider at speed),
// then rebuilds the view matrix from them. Skipped while the head pose owns the camera: the
// view stays rigid with the car and only the head moves it, the field of view stays the
// camera's own (which the VR cockpit replaces anyway), and the layers keep running (their
// springs carry on, so switching back is smooth).
extern "C" REX_FUNC(__imp__sub_82853DD0);
extern "C" REX_FUNC(sub_82853DD0) {
  if (PoseOwnsCamera(base, ctx.r3.u32)) {
    static std::atomic<bool> logged{false};
    if (!logged.exchange(true)) REXLOG_INFO("VR: the in-car camera's camera physics are off while the head pose drives it");
    return;
  }
  __imp__sub_82853DD0(ctx, base);
}

// The director's near-plane accessor (director: the active camera's virtual function +32), which
// both readers of the view matrix call for the clip planes (sub_825A9D20's SetZClip and the
// render-side view state, the frustum). Inside a posed VR cockpit view it answers with
// vr_near_plane_cm when that is nearer: the in-car camera's 10 cm cut the roof and the door open
// when the head moved toward them (turned 70-90 degrees toward the driver's door the head moves
// 8-10 cm sideways and back, docs/vr.md "Version 3").
extern "C" REX_FUNC(__imp__sub_8284EF98);
extern "C" REX_FUNC(sub_8284EF98) {
  __imp__sub_8284EF98(ctx, base);
  if (posed_near > 0 && ctx.f1.f64 > posed_near) {
    static std::atomic<bool> logged{false};
    if (!logged.exchange(true))
      REXLOG_INFO("VR: the in-car view's near plane is {:.3f} m instead of the camera's {:.3f} m",
                  posed_near, ctx.f1.f64);
    ctx.f1.f64 = posed_near;
  }
}

// The view's presentation camera update (view = CSplitView: +8 director, +40 camera).
extern "C" REX_FUNC(__imp__sub_825A9D20);
extern "C" REX_FUNC(sub_825A9D20) {
  const uint32_t view = ctx.r3.u32;
  PosedView posed(ctx, base, Valid(view) ? Load32(base, view + 8) : 0, "view");
  // Capture the exact submitted gameplay view, including native look-around
  // and blends, on its owning thread. Never read that matrix from render.
  if (REXCVAR_GET(forza_minimap_camera) && !REXCVAR_GET(vr_head_pose_test) &&
      !forza::xr::CockpitActive() && Valid(view)) {
    const auto director = Load32(base, view + 8);
    if (Valid(director) && director == FirstViewDirector(base)) {
      std::array<float, 16> matrix;
      for (size_t i = 0; i < matrix.size(); ++i)
        matrix[i] = LoadFloat(base, director + kViewMatrix + uint32_t(i * 4));
      forza::minimap::heading.Publish(matrix,
          forza::camera::camera_world.load(std::memory_order_relaxed), forza::minimap::NowMs());
    }
  }
  __imp__sub_825A9D20(ctx, base);
}

// View 0's frustum for the game-side visibility.
extern "C" REX_FUNC(__imp__sub_829A4860);
extern "C" REX_FUNC(sub_829A4860) {
  const bool posing = forza::replay::CameraEnabled() || REXCVAR_GET(vr_head_pose_test) || forza::xr::CockpitActive();
  PosedView posed(ctx, base, posing ? FirstViewDirector(base) : 0, "frustum");
  __imp__sub_829A4860(ctx, base);
}

// Split-view camera setup (TU4 82622558): posts the listener pose (message id 7) from the
// director's position/forward/up. While the free camera is detached, swap those fields for this
// call only so FMOD hears the camera; leave them restored so streaming stays on the car.
extern "C" REX_FUNC(__imp__sub_825AA358);
extern "C" REX_FUNC(sub_825AA358) {
  struct ListenerPose {
    uint8_t* position = nullptr;
    uint8_t* forward = nullptr;
    uint8_t* up = nullptr;
    uint8_t saved_position[16]{};
    uint8_t saved_forward[12]{};
    uint8_t saved_up[12]{};
    bool armed = false;
    ~ListenerPose() {
      if (!armed) return;
      std::memcpy(position, saved_position, sizeof(saved_position));
      std::memcpy(forward, saved_forward, sizeof(saved_forward));
      std::memcpy(up, saved_up, sizeof(saved_up));
    }
  } pose;
  forza::camera_listener::Pose published;
  if (REXCVAR_GET(camera_audio_listener) && forza::camera_listener::Snapshot(published)) {
    const uint32_t director = FirstViewDirector(base);
    if (Valid(director)) {
      pose.position = forza::GuestPtr(base, director + kDirectorPosition);
      pose.forward = forza::GuestPtr(base, director + kDirectorForward);
      pose.up = forza::GuestPtr(base, director + kDirectorUp);
      std::memcpy(pose.saved_position, pose.position, sizeof(pose.saved_position));
      std::memcpy(pose.saved_forward, pose.forward, sizeof(pose.saved_forward));
      std::memcpy(pose.saved_up, pose.up, sizeof(pose.saved_up));
      for (int i = 0; i < 3; ++i) {
        PutFloat(pose.position + 4 * i, published.eye[i]);
        PutFloat(pose.forward + 4 * i, published.forward[i]);
        PutFloat(pose.up + 4 * i, published.up[i]);
      }
      PutFloat(pose.position + 12, 1.f);
      pose.armed = true;
      static const bool trace = std::getenv("FORZA_CAMERA_LISTENER_TRACE") != nullptr;
      if (trace) {
        static std::atomic<uint32_t> samples{0};
        if (samples.fetch_add(1, std::memory_order_relaxed) % 60 == 0) {
          // Guest position now holds the camera; the saved bytes are the car.
          float car_eye[3];
          for (int i = 0; i < 3; ++i) {
            const uint32_t bits = uint32_t(pose.saved_position[4 * i]) << 24 |
                                  uint32_t(pose.saved_position[4 * i + 1]) << 16 |
                                  uint32_t(pose.saved_position[4 * i + 2]) << 8 |
                                  uint32_t(pose.saved_position[4 * i + 3]);
            std::memcpy(&car_eye[i], &bits, 4);
          }
          REXLOG_INFO(
              "Camera listener: eye {:.2f} {:.2f} {:.2f} (car was {:.2f} {:.2f} {:.2f}), "
              "velocity {:.2f} {:.2f} {:.2f}",
              published.eye[0], published.eye[1], published.eye[2], car_eye[0], car_eye[1],
              car_eye[2], published.velocity[0], published.velocity[1], published.velocity[2]);
        }
      }
    }
  }
  __imp__sub_825AA358(ctx, base);
}

// CPresentationCamera::SetViewTransform(camera, matrix by value) on the render thread: the
// matrix is stored at camera + 16. In the VR cockpit, a posed matrix names the frame's tag.
extern "C" REX_FUNC(__imp__sub_823EB7A0);
extern "C" REX_FUNC(sub_823EB7A0) {
  const uint32_t camera = ctx.r3.u32;
  __imp__sub_823EB7A0(ctx, base);
  if (forza::xr::CockpitActive() && Valid(camera))
    forza::xr::OnRenderView(camera, forza::GuestPtr(base, camera + kRenderCameraMatrix));
}
