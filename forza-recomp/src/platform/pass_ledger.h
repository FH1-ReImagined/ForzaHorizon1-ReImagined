// forza - the pass ledger's game side without guest memory (src/hooks/pass_ledger.cpp,
// docs/rendering.md "Pass ledger"): the marks the render thread writes into its command stream
// at the D3D flush points (ReIGlue 0670, rex/graphics/fh1_host_packet.h kOpPassClass and
// kOpPassEnd: keep the two the same), the draw class of a flush call, the draws of a command
// list, and the label of a segment of the frame.
//
// A segment ends after each Resolve and before the swap. Its label is the first presentation
// pass (the track's or the procedural models' pass argument) drawn in it, with how many segments
// of that pass came before it in the frame ("p6 #1"); in a segment with only cars, their pass
// argument ("c2 #0": cars number their passes otherwise); "mask #k" inside the sun's shadow mask
// function; otherwise the last named segment's label and how many segments after it this one is
// ("p4 #0 +3": the third after the scene's first).
//
// The deletion switch (test only; docs/rendering.md "Pass deletion"): with FORZA_TEST_SKIP_PASS
// set, every class mark also carries the segment's pass id so far (Labeler::Provisional, a tenth
// word) and a class mark is written whenever it changes, so that the plugin knows a draw's pass
// when it records it; FORZA_TEST_SKIP_LIST_GROUPS names the list groups (pass * 3 + layer) whose
// command lists the render thread does not run (SkipGroups).
#pragma once

#include <cstdint>
#include <cstring>
#include <unordered_map>

namespace forza::pass_ledger {

constexpr uint32_t kMagic = 0x4648314Eu;  // "FH1N"
constexpr uint32_t kOpPassClass = 0x30, kOpPassEnd = 0x31;
constexpr uint32_t kClassWords = 9, kEndWords = 11;
constexpr uint32_t kClassWordsWithPass = 10;  // FORZA_TEST_SKIP_PASS: [9] the pass id so far

enum Class : uint32_t {
  kClassD3D = 0,
  kClassUp = 1,
  kClassClear = 2,
  kClassTrack = 3,
  kClassProcedural = 4,
  kClassCar = 5,
  kClassOtherList = 6,
  kClassNone = 7,
};
constexpr uint32_t kNoClass = 0xFF;  // nothing emitted yet: the next draw's class is marked
constexpr uint32_t ClassWord(uint32_t cls, uint32_t layer) { return cls | (layer & 3) << 4; }

enum Kind : uint32_t { kKindStart = 1, kKindPresentation = 2, kKindShadowMask = 3, kKindCars = 5 };
constexpr uint32_t Label(uint32_t kind, uint32_t pass, uint32_t occurrence, uint32_t after) {
  return (kind & 0xFF) << 24 | (pass & 0xFF) << 16 | (occurrence & 0xFF) << 8 | (after & 0xFF);
}

// The flush points (src/hooks/native_device.h Point), as the ledger sees them.
enum class Flush : uint32_t { kDraw, kUp, kClear, kList, kResolve, kSwap, kTiling, kOther };

// The class of a flush call's commands: a list takes the scope it runs in (the track, the
// procedural models, a car; none: another list); D3D's own draws are D3D, UP or clear wherever
// they are. kNoClass for calls that draw nothing (they keep the class in progress).
constexpr uint32_t ClassOf(Flush flush, uint32_t scope_class, uint32_t scope_layer) {
  switch (flush) {
    case Flush::kDraw:
      return ClassWord(kClassD3D, 0);
    case Flush::kUp:
      return ClassWord(kClassUp, 0);
    case Flush::kClear:
      return ClassWord(kClassClear, 0);
    case Flush::kList:
      if (scope_class == kClassTrack || scope_class == kClassProcedural)
        return ClassWord(scope_class, scope_layer);
      if (scope_class == kClassCar) return ClassWord(kClassCar, 0);
      return ClassWord(kClassOtherList, 0);
    default:
      return kNoClass;
  }
}

// The draw packets of a command list's PM4 (DRAW_INDX and DRAW_INDX_2, predicated or not), in
// `count` words (host order); -1 if a packet runs past the end.
inline int CountDraws(const uint32_t* words, uint32_t count) {
  int draws = 0;
  for (uint32_t i = 0; i < count;) {
    const uint32_t h = words[i];
    uint32_t size;
    switch (h >> 30) {
      case 0:
        size = 2 + ((h >> 16) & 0x3FFF);
        break;
      case 1:
        size = 3;
        break;
      case 2:
        size = 1;
        break;
      default: {
        size = 2 + ((h >> 16) & 0x3FFF);
        const uint32_t opcode = (h >> 8) & 0x7F;
        if (opcode == 0x22 || opcode == 0x36) ++draws;
      } break;
    }
    if (size > count - i) return -1;
    i += size;
  }
  return draws;
}

// What a segment saw, and the labels of the frame's segments.
class Labeler {
 public:
  // At a flush in the segment: the presentation pass of the scope it is in (-1 none), whether
  // that scope is a car's, whether the sun's shadow mask function is running, and (for the
  // deletion switch's prediction) the call's draw class (ClassOf; kNoClass: it draws nothing).
  void Saw(int pass, bool car, bool mask, uint32_t cls = kNoClass) {
    if (mask) mask_ = true;
    if (predict_ && cls != kNoClass) Started(pass, car, cls);
    if (pass < 0 || pass >= 8) return;
    int& first = car ? car_pass_ : pass_;
    if (first < 0) first = pass;
  }
  // The segment ends: its label.
  uint32_t End() {
    uint32_t label;
    if (mask_) {
      label = base_ = Label(kKindShadowMask, 0, mask_count_++, 0);
      after_ = 0;
    } else if (pass_ >= 0) {
      label = base_ = Label(kKindPresentation, uint32_t(pass_), pass_count_[pass_]++, 0);
      after_ = 0;
    } else if (car_pass_ >= 0) {
      label = base_ = Label(kKindCars, uint32_t(car_pass_), car_count_[car_pass_]++, 0);
      after_ = 0;
    } else {
      label = base_ | (++after_ < 0xFF ? after_ : 0xFF);
    }
    mask_ = false;
    pass_ = car_pass_ = -1;
    if (predict_) {
      // What this segment drew first, at each step, predicts its label from now on.
      if (!partial_) {
        for (uint32_t i = 0; i < starts_count_; ++i) Learn(last_, starts_[i], at_, label);
      }
      last_ = label;
      ++at_;
      start_ = starts_[0] = kStartNone;
      starts_count_ = 1;
      predicted_ = Predict();
    }
    return label;
  }
  // The frame ends (after the swap's segment end).
  void Frame() {
    base_ = Label(kKindStart, 0, 0, 0);
    after_ = 0;
    mask_count_ = 0;
    std::memset(pass_count_, 0, sizeof(pass_count_));
    std::memset(car_count_, 0, sizeof(car_count_));
    if (predict_) {
      // The frame the switch was read in is a part of one (the game reads it at the shadow
      // mask): nothing was learnt from it.
      partial_ = false;
      last_ = kFrameStart;
      at_ = 0;
      start_ = starts_[0] = kStartNone;
      starts_count_ = 1;
      predicted_ = Predict();
    }
  }

  // The deletion switch: the label the segment in progress has so far, for the draws the plugin
  // records before the segment ends. What the segment has drawn decides it as End() would once
  // a shadow mask or a presentation pass has been seen. Before that (a clear, D3D's own draws,
  // other lists, a car drawn before the track's lists), the label is predicted from what the
  // segment drew first and the label of the segment before it: the label that segments after
  // the same label which started the same way had, at the same place in an earlier frame first,
  // else the last one. What a segment drew first: nothing yet (a clear only), D3D's own or UP
  // draws, a list outside the track's, the procedural models' and the cars' scopes, or a car of
  // pass N (a car overrides the others). The frame's structure can change from one frame to the
  // next without changing that (the shadow maps' segments at 30 fps: a second shadow map that
  // starts with D3D draws, or the cars' segment that starts with other lists, after the first
  // one), so a segment's first draws of its own kind already name it; what cannot be told apart
  // is the same start ending as different labels (its clear before any other draw; a car's
  // segment the track draws lists into after the cars, or not). End() can then differ: the
  // plugin counts the draws whose pass id was not their segment's. Off (without SetPrediction),
  // only End() is used.
  // `mid_frame`: switched on inside a frame, which teaches nothing.
  void SetPrediction(bool on, bool mid_frame = true) {
    predict_ = on;
    partial_ = mid_frame;
  }
  uint32_t Provisional() const {
    if (mask_) return Label(kKindShadowMask, 0, mask_count_, 0);
    if (pass_ >= 0) return Label(kKindPresentation, uint32_t(pass_), pass_count_[pass_], 0);
    if (predicted_) return predicted_;
    if (car_pass_ >= 0) return Label(kKindCars, uint32_t(car_pass_), car_count_[car_pass_], 0);
    return base_ | (after_ + 1 < 0xFF ? after_ + 1 : 0xFF);
  }

 private:
  static constexpr uint32_t kFrameStart = 0;  // not a label (kinds start at 1)
  // What a segment drew first (`start_`): nothing yet, D3D's own or UP draws, another list, or
  // kStartCar | a car's pass.
  static constexpr uint32_t kStartNone = 0, kStartD3D = 1, kStartList = 2, kStartCar = 0x100;
  static constexpr size_t kSeenMax = 4096;
  void Started(int pass, bool car, uint32_t cls) {
    uint32_t start = start_;
    if (car && pass >= 0 && pass < 8) {
      if (!(start_ & kStartCar)) start = kStartCar | uint32_t(pass);
    } else if (start_ == kStartNone) {
      const uint32_t c = cls & 0xF;
      if (c == kClassD3D || c == kClassUp) {
        start = kStartD3D;
      } else if (c == kClassOtherList) {
        start = kStartList;
      }
    }
    if (start == start_) return;
    start_ = start;
    if (starts_count_ < 3) starts_[starts_count_++] = start;
    predicted_ = Predict();
  }
  // The segments after the label `after` that started with `start` (the key): the label the last
  // one ended as, and the label at each place in the frame it was seen at (up to four places).
  struct Seen {
    uint32_t label = 0;
    uint32_t place[4] = {}, place_label[4] = {};  // place + 1 (0: free)
    uint32_t next = 0;                            // the slot replaced next when all are used
  };
  static uint64_t Key(uint32_t after, uint32_t start) { return uint64_t(after) << 32 | start; }
  // A segment `at` of its frame, after `after`, that started with `start`, ended as `label`.
  void Learn(uint32_t after, uint32_t start, uint32_t at, uint32_t label) {
    if (seen_.size() >= kSeenMax) seen_.clear();
    Seen& e = seen_[Key(after, start)];
    e.label = label;
    uint32_t slot = 4;
    for (uint32_t i = 0; i < 4 && slot == 4; ++i) {
      if (e.place[i] == at + 1 || !e.place[i]) slot = i;
    }
    if (slot == 4) slot = e.next++ % 4;
    e.place[slot] = at + 1;
    e.place_label[slot] = label;
  }
  // The label learnt for (after, start): at the same place first, else the last one; 0: none.
  uint32_t Find(uint32_t after, uint32_t start) const {
    const auto it = seen_.find(Key(after, start));
    if (it == seen_.end()) return 0;
    for (uint32_t i = 0; i < 4; ++i) {
      if (it->second.place[i] == at_ + 1) return it->second.place_label[i];
    }
    return it->second.label;
  }
  // The segment in progress's label as predicted (0: none). A car's segment no earlier segment
  // started like is the car's own label.
  uint32_t Predict() const {
    if (const uint32_t label = Find(last_, start_)) return label;
    if (start_ & kStartCar) return 0;
    return start_ != kStartNone ? Find(last_, kStartNone) : 0;
  }
  bool mask_ = false;
  int pass_ = -1, car_pass_ = -1;
  uint32_t base_ = Label(kKindStart, 0, 0, 0);
  uint32_t after_ = 0;
  uint32_t mask_count_ = 0;
  uint32_t pass_count_[8] = {}, car_count_[8] = {};
  // The prediction: the segments seen since the first full frame, the last label ended in this
  // frame and how many segments ended in it, the segment in progress's start (and the starts it
  // went through), and its label as predicted (0: none).
  bool predict_ = false, partial_ = false;
  std::unordered_map<uint64_t, Seen> seen_;
  uint32_t last_ = kFrameStart, at_ = 0, predicted_ = 0;
  uint32_t start_ = kStartNone, starts_[3] = {kStartNone, 0, 0}, starts_count_ = 1;
};

// The numbers of the flush calls of one class since the previous mark.
struct Interval {
  uint64_t flush_ns = 0;
  uint32_t calls = 0, draws = 0, runs = 0;
};

inline uint32_t Clamp32(uint64_t v) { return v > 0xFFFFFFFFull ? 0xFFFFFFFFu : uint32_t(v); }

// kOpPassClass (host order): the class changes from `old_class` to `new_class`. With the
// deletion switch, `out` has kClassWordsWithPass words and [9] is the pass id so far.
inline void ClassMark(uint32_t seq, uint32_t new_class, uint32_t old_class, const Interval& i,
                      uint32_t* out) {
  const uint32_t w[kClassWords] = {kMagic,      kOpPassClass, seq,     new_class, old_class,
                                   Clamp32(i.flush_ns), i.calls, i.draws, i.runs};
  std::memcpy(out, w, sizeof(w));
}
inline void ClassMarkWithPass(uint32_t seq, uint32_t new_class, uint32_t old_class,
                              const Interval& i, uint32_t pass_id, uint32_t* out) {
  ClassMark(seq, new_class, old_class, i, out);
  out[kClassWords] = pass_id;
}
// kOpPassEnd (host order).
inline void EndMark(uint32_t seq, uint32_t label, uint64_t cpu_ns, uint32_t cls, const Interval& i,
                    uint32_t other_device, uint32_t* out) {
  const uint32_t w[kEndWords] = {kMagic,  kOpPassEnd, seq,     label,  Clamp32(cpu_ns),
                                 cls,     Clamp32(i.flush_ns), i.calls, i.draws, i.runs,
                                 other_device};
  std::memcpy(out, w, sizeof(w));
}

// FORZA_TEST_SKIP_LIST_GROUPS: list groups (pass * 3 + layer, 0-20) separated by commas, as a
// mask (bit g: group g). `bad` counts the parts that are not a group.
inline uint32_t ParseSkipGroups(const char* text, uint32_t* bad) {
  uint32_t mask = 0, wrong = 0;
  while (text && *text) {
    while (*text == ' ' || *text == ',') ++text;
    if (!*text) break;
    uint32_t value = 0, digits = 0;
    while (*text >= '0' && *text <= '9' && digits < 4) {
      value = value * 10 + uint32_t(*text++ - '0');
      ++digits;
    }
    const bool end = !*text || *text == ',' || *text == ' ';
    if (digits && end && value < 21) {
      mask |= 1u << value;
    } else {
      ++wrong;
      while (*text && *text != ',') ++text;
    }
  }
  if (bad) *bad = wrong;
  return mask;
}

}  // namespace forza::pass_ledger
