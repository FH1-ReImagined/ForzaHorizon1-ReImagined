// TU4 CCarPresentationDeferred copies each transform by value into an owned
// command before sub_82425038 publishes it. Change that copy only. The game's
// original matrix on the producer stack also feeds other systems (82544060).
// tu_address_map: TU4 addresses
#include "../platform/guest_addr.h"
#if FORZA_TU4 && defined(_WIN32)
#include "../platform/creator_replay.h"
#include "../platform/guest_memory.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <bit>
#include <cmath>
#include <cstring>
#include <cstdlib>

extern "C" REX_FUNC(__imp__sub_82543E70);
extern "C" REX_FUNC(__imp__sub_825318C8);
extern "C" REX_FUNC(__imp__sub_825159F0);
extern "C" REX_FUNC(__imp__sub_82425038);

namespace {
uint32_t Word(uint8_t* base, uint32_t address) {
  uint32_t word;
  std::memcpy(&word, forza::GuestPtr(base, address), 4);
  return std::byteswap(word);
}
bool Address(uint32_t address) { return address >= 0x100000 && address < 0xefff0000 && !(address & 3); }
struct Submission {
  uint32_t vehicle, deferred, render;
  uint32_t frame_sp;
  float shown[16]{};
  bool replay = false;
};
thread_local Submission* submission = nullptr;
struct Scope {
  Submission* previous = submission;
  explicit Scope(Submission* current) { submission = current; }
  ~Scope() { submission = previous; }
};

// Both setters are issued by one vehicle update. Capture the actor identity at
// entry; the game has selected a real vehicle here. Match its local-driver kind
// and both presentation pointers again against the native packet at publication.
bool LocalVehicle(uint8_t* base, uint32_t vehicle) {
  if (!Address(vehicle) || Word(base, vehicle + 0x2DD0) != 0) return false;
  const auto root = Word(base, 0x833CAAE4);
  if (!Address(root)) return false;
  const auto owner = Word(base, root + 4);
  if (!Address(owner)) return false;
  const auto list = Word(base, owner + 4);
  if (!Address(list)) return false;
  const auto first = Word(base, list + 0x80), end = Word(base, list + 0x84);
  if (!Address(first) || end < first || end - first > 256 || ((end - first) % 4)) return false;
  for (auto slot = first; slot < end; slot += 4)
    if (Word(base, slot) == vehicle) return true;
  return false;
}

// 825159F0 builds four world-space wheel poses from the live physics wheel
// basis and position (virtual +616 and +564). Its +160 presentation call at
// 82515D24 queues CParams2ICarPresentationSetTireTransform. The render callback
// passes the index and matrix by value to the unified renderer (82E94D18).
void ApplyWheel(PPCContext& ctx, uint8_t* base, const Submission& s) {
  const auto record = ctx.r7.u32;
  if (ctx.r1.u32 != s.frame_sp - 128 || ctx.r3.u32 != s.deferred - 8 ||
      ctx.r4.u32 != 0x82E7E0B0 || ctx.r5.u32 != s.render || ctx.r6.u32 != 80 ||
      !Address(record) || Word(base, record) != 0x82254B00 ||
      Word(base, record + 4) != s.render) return;
  const auto wheel = Word(base, record + 8);
  if (wheel >= 4) return;
  const uint64_t identity = (uint64_t(s.vehicle) << 32) | s.render;
  float live[16], shown[16];
  for (int i = 0; i < 16; ++i)
    live[i] = std::bit_cast<float>(Word(base, record + 16 + 4 * i));
  if (!forza::replay::PlayerWheelPose(identity, wheel, live, shown)) return;
  for (int i = 0; i < 16; ++i) {
    const auto word = std::byteswap(std::bit_cast<uint32_t>(shown[i]));
    std::memcpy(forza::GuestPtr(base, record + 16 + i * 4), &word, sizeof(word));
  }
  static thread_local unsigned logged_wheels = 0;
  if (!(logged_wheels & (1u << wheel))) {
    logged_wheels |= 1u << wheel;
    REXLOG_INFO("Creator replay: queueing wheel {} player {:016X} live ({:.2f},{:.2f},{:.2f}) shown ({:.2f},{:.2f},{:.2f})",
                wheel, identity, live[12], live[13], live[14], shown[12], shown[13], shown[14]);
  }
}

void Apply(PPCContext& ctx, uint8_t* base, Submission& s, bool relative) {
  // The vehicle and the two deferred setters have known TU4 stack frames.
  const auto record = ctx.r7.u32;
  if (ctx.r1.u32 != s.frame_sp - (relative ? 128 : 112) ||
      ctx.r3.u32 != s.deferred - 8 || ctx.r5.u32 != s.render ||
      ctx.r6.u32 != (relative ? 96u : 80u) || !Address(record) ||
      ctx.r4.u32 != (relative ? 0x82E7E688u : 0x82E7DDE8u) ||
      Word(base, record) != (relative ? 0x82254A98u : 0x82254A90u) ||
      Word(base, record + 4) != s.render) return;
  float matrix[16];
  if (!relative) {
    for (int i = 0; i < 16; ++i)
      matrix[i] = std::bit_cast<float>(Word(base, record + 16 + 4 * i));
    const uint64_t identity = (uint64_t(s.vehicle) << 32) | s.render;
    static const bool trace = [] {
      const char* value = std::getenv("FORZA_REPLAY_TRACE");
      return value && std::strcmp(value, "1") == 0;
    }();
    static thread_local bool traced = false;
    if (trace && !traced) {
      traced = true;
      auto& recorder = forza::replay::Capture();
      std::lock_guard lock(recorder.mutex);
      REXLOG_INFO("Creator replay: matched transform player {:016X}, world {:08X}, rows [{},{},{},{}] "
                  "[{},{},{},{}] [{},{},{},{}] [{},{},{},{}]",
                  identity, recorder.world, matrix[0],matrix[1],matrix[2],matrix[3],
                  matrix[4],matrix[5],matrix[6],matrix[7],matrix[8],matrix[9],matrix[10],matrix[11],
                  matrix[12],matrix[13],matrix[14],matrix[15]);
    }
    s.replay = forza::replay::PlayerRenderPose(identity, matrix, s.shown);
    if (!s.replay) return;
    static thread_local bool reported = false, reported_separation = false;
    const float dx = matrix[12] - s.shown[12], dy = matrix[13] - s.shown[13], dz = matrix[14] - s.shown[14];
    if (!reported || (!reported_separation && dx*dx + dy*dy + dz*dz > 4)) {
      REXLOG_INFO("Creator replay: queueing player {:016X} live ({:.2f},{:.2f},{:.2f}) shown ({:.2f},{:.2f},{:.2f})",
                  identity, matrix[12], matrix[13], matrix[14], s.shown[12], s.shown[13], s.shown[14]);
      if (dx*dx + dy*dy + dz*dz > 4) reported_separation = true;
      reported = true;
    }
  } else if (!s.replay) {
    return;
  }
  std::memcpy(matrix, s.shown, sizeof(matrix));
  // Slot 44's separate fixed18 origin remains live. The native consumer
  // 82E983B8 uses (oldOrigin - newOrigin)/2^18 for its previous matrix.
  if (relative) {
    for (int axis = 0; axis < 3; ++axis)
      matrix[12 + axis] -= std::ldexp(float(std::bit_cast<int32_t>(Word(base, record + 80 + 4 * axis))), -18);
  }
  for (int i = 0; i < 16; ++i) {
    const auto word = std::byteswap(std::bit_cast<uint32_t>(matrix[i]));
    std::memcpy(forza::GuestPtr(base, record + 16 + i * 4), &word, sizeof(word));
  }
}
}  // namespace

namespace {
template<auto Original, uint32_t FrameBytes>
void UpdateVehicle(PPCContext& ctx, uint8_t* base) {
  if (!forza::replay::CameraEnabled()) {
    Original(ctx, base);
    return;
  }
  const auto vehicle = ctx.r3.u32;
  const auto deferred = LocalVehicle(base, vehicle) ? Word(base, vehicle + 0x2D94) : 0;
  const auto render = Address(deferred) ? Word(base, deferred + 4) : 0;
  Submission state{vehicle, deferred, render, ctx.r1.u32 - FrameBytes};
  Scope scope(Address(render) ? &state : nullptr);
  Original(ctx, base);
}
}  // namespace

extern "C" REX_FUNC(sub_82543E70) { UpdateVehicle<__imp__sub_82543E70, 528>(ctx, base); }
extern "C" REX_FUNC(sub_825318C8) { UpdateVehicle<__imp__sub_825318C8, 336>(ctx, base); }

extern "C" REX_FUNC(sub_825159F0) { UpdateVehicle<__imp__sub_825159F0, 1040>(ctx, base); }

extern "C" REX_FUNC(sub_82425038) {
  if (submission && ctx.lr == 0x82E80EF0) ApplyWheel(ctx, base, *submission);
  if (submission && (ctx.lr == 0x82E80434 || ctx.lr == 0x82E804FC))
    Apply(ctx, base, *submission, ctx.lr == 0x82E804FC);
  __imp__sub_82425038(ctx, base);
}
#endif
