#pragma once
// A converted FM4 circuit's streamed textures (#824, src/hooks/fm4_track.cpp): the memory the
// hook gives a texture's data when the game's own heap for it is full, and which failed
// allocation is a streamed texture's. No game, no SDK: tests/fm4_stream_textures_test.cpp.

#include <cstdint>
#include <deque>
#include <iterator>
#include <map>
#include <unordered_map>

namespace forza::fm4_stream_textures {

// The return address of the texture load's allocation (TU4 sub_82CEBE10 calls sub_82423000 at
// 0x82CEBF90 for the whole of a texture's _0x<id>.bix file). Only that caller's failed
// allocations are taken over: the heap's other users keep the game's own behaviour.
constexpr uint32_t kTextureLoadReturn = 0x82CEBF94;
constexpr bool IsTextureLoad(uint32_t return_address) {
  return return_address == kTextureLoadReturn;
}

constexpr uint32_t kPage = 4096;
// Guest memory is taken a chunk at a time and kept; at most kMaxChunks of them. A lap of Le
// Mans held 28 MB at most, of Suzuka 16 MB.
constexpr uint32_t kChunkBytes = 8u << 20;
constexpr uint32_t kMaxChunks = 8;
// A block given back is not handed out again for this long: the emulated GPU's thread draws
// the frames already queued after the game's thread has let their textures go, and for those
// frames the texels must still be there (as they are in the game's own heap until the block is
// used again). It is not what keeps other textures' texels out of a block: see Arena.
constexpr uint64_t kReuseDelayMs = 2000;
// A chunk the guest's heap had no room for is not asked for again for this long. Every failed
// texture load would ask (hundreds a second at a busy place), each with error lines in the log.
constexpr uint64_t kChunkRetryMs = 1000;

constexpr uint32_t Rounded(uint32_t size) { return (size + kPage - 1) & ~(kPage - 1); }

// Blocks of whole pages cut from the chunks, first fit, neighbours joined when they come back.
// The chunks stay allocated for the whole session, which is what keeps the texels right: the
// emulated GPU is told of every write to memory that stays allocated, also when a block is
// used again at once. Memory released to the guest's heap is another matter (fm4_track.cpp):
// a frame still queued can read it once more, the GPU side then holds its copy as up to date
// with nothing watching the pages, and what is written there after the next allocation is
// never seen. Not thread safe (the hook locks).
// The heap 0x21 overflow (src/platform/fixed_gpu_heap.h, #787) also keeps a pool with no reuse
// delay and best fit, for blocks over one chunk: `reuse_delay_ms` and `best_fit`.
class Arena {
 public:
  explicit Arena(uint64_t reuse_delay_ms = kReuseDelayMs, bool best_fit = false)
      : reuse_delay_ms_(reuse_delay_ms), best_fit_(best_fit) {}
  // A chunk of guest memory to cut blocks from (the hook allocates it).
  void AddChunk(uint32_t address, uint32_t bytes) {
    ++chunks_;
    capacity_ += bytes;
    refused_ = false;
    Free(address, bytes);
  }
  // Whether the hook may ask the guest's heap for another chunk now: fewer than kMaxChunks,
  // and no request was refused in the last kChunkRetryMs.
  bool MayAddChunk(uint64_t now_ms) const { return chunks_ < kMaxChunks && now_ms >= ask_again_ms_; }
  // The guest's heap had no chunk to give. True the first time since a chunk was last added:
  // the hook logs it once.
  bool ChunkRefused(uint64_t now_ms) {
    ask_again_ms_ = now_ms + kChunkRetryMs;
    const bool first = !refused_;
    refused_ = true;
    return first;
  }
  // A block of at least `bytes`, or 0 when no free run is long enough (the hook then adds a
  // chunk, or the allocation fails as it did). `now_ms` is any clock that does not go back.
  // The first run long enough, or with best fit the shortest (the lowest of equal ones). A block
  // starts on a multiple of `alignment` (a power of two; up to a page, every block does): the
  // pages before it in its run stay free.
  uint32_t Take(uint32_t bytes, uint64_t now_ms) { return Take(bytes, kPage, now_ms); }
  uint32_t Take(uint32_t bytes, uint32_t alignment, uint64_t now_ms) {
    Settle(now_ms);
    // So near 4 GB that rounding up to whole pages would wrap to a block of nothing.
    if (bytes > UINT32_MAX - (kPage - 1)) return 0;
    if (alignment < kPage) alignment = kPage;
    if (alignment & (alignment - 1)) return 0;
    bytes = Rounded(bytes ? bytes : 1);
    auto found = free_.end();
    uint32_t found_start = 0;
    for (auto it = free_.begin(); it != free_.end(); ++it) {
      const uint64_t start = (uint64_t(it->first) + alignment - 1) & ~uint64_t(alignment - 1);
      if (start + bytes > uint64_t(it->first) + it->second) continue;
      if (found != free_.end() && it->second >= found->second) continue;
      found = it;
      found_start = uint32_t(start);
      if (!best_fit_ || it->second == bytes) break;
    }
    if (found == free_.end()) return 0;
    const uint32_t run = found->first, length = found->second;
    const uint32_t before = found_start - run, rest = length - before - bytes;
    free_.erase(found);
    if (before) free_.emplace(run, before);
    if (rest) free_.emplace(found_start + bytes, rest);
    used_.emplace(found_start, bytes);
    held_ += bytes;
    if (held_ > peak_) peak_ = held_;
    return found_start;
  }
  // A block cut from a block given back whose reuse delay is not over, or 0: the one given back
  // first whose place (with the free runs next to it) holds `bytes` at `alignment`, at the
  // lowest address it fits. The others keep waiting, and so do the pages of that one the block
  // does not cover, until their own time. Only for when there is no other room at all (the heap
  // 0x21 overflow at its cap, src/platform/fixed_gpu_heap.h, #1098): a frame still queued may
  // then read the new data.
  uint32_t TakeWaiting(uint32_t bytes, uint32_t alignment, uint64_t now_ms) {
    Settle(now_ms);
    if (bytes > UINT32_MAX - (kPage - 1)) return 0;
    if (alignment < kPage) alignment = kPage;
    if (alignment & (alignment - 1)) return 0;
    const uint64_t need = Rounded(bytes ? bytes : 1);
    for (auto it = cooling_.begin(); it != cooling_.end(); ++it) {
      const uint64_t wait_start = it->address, wait_end = wait_start + it->bytes;
      uint64_t start = wait_start, end = wait_end;
      auto after = free_.lower_bound(it->address);
      const bool run_after = after != free_.end() && after->first == wait_end;
      if (run_after) end += after->second;
      auto before = after;
      const bool run_before = after != free_.begin() &&
                              uint64_t(std::prev(after)->first) + std::prev(after)->second == wait_start;
      if (run_before) start = (--before)->first;
      const uint64_t low = (start + alignment - 1) & ~uint64_t(alignment - 1), high = low + need;
      if (high > end) continue;
      // The free runs next to it give up the part the block covers; the waiting block keeps
      // waiting for the rest of it, with the time it had (cooling_ stays in that order).
      const uint64_t ready_ms = it->ready_ms;
      if (run_after) free_.erase(after);
      if (run_before) free_.erase(before);
      const auto pieces = [&](uint64_t from, uint64_t to, auto&& keep) {
        if (from < low && from < to) keep(from, (low < to ? low : to) - from);
        if (high < to && from < to) {
          const uint64_t rest = high > from ? high : from;
          keep(rest, to - rest);
        }
      };
      pieces(start, wait_start, [&](uint64_t a, uint64_t n) { Free(uint32_t(a), uint32_t(n)); });
      pieces(wait_end, end, [&](uint64_t a, uint64_t n) { Free(uint32_t(a), uint32_t(n)); });
      it = cooling_.erase(it);
      pieces(wait_start, wait_end, [&](uint64_t a, uint64_t n) {
        it = std::next(cooling_.insert(it, {uint32_t(a), uint32_t(n), ready_ms}));
      });
      used_.emplace(uint32_t(low), uint32_t(need));
      held_ += need;
      if (held_ > peak_) peak_ = held_;
      ++early_;
      return uint32_t(low);
    }
    return 0;
  }
  // A block given back; false when the address is not a block of this arena in use.
  bool Give(uint32_t address, uint64_t now_ms) {
    auto it = used_.find(address);
    if (it == used_.end()) return false;
    cooling_.push_back({address, it->second, now_ms + reuse_delay_ms_});
    held_ -= it->second;
    used_.erase(it);
    return true;
  }
  uint32_t chunks() const { return chunks_; }
  uint64_t capacity() const { return capacity_; }
  uint32_t blocks() const { return uint32_t(used_.size()); }  // in use
  uint64_t held() const { return held_; }                      // bytes in use
  uint64_t peak() const { return peak_; }
  uint64_t early() const { return early_; }  // blocks TakeWaiting handed out

 private:
  struct Cooling {
    uint32_t address, bytes;
    uint64_t ready_ms;
  };
  // The blocks whose delay is over become free runs.
  void Settle(uint64_t now_ms) {
    while (!cooling_.empty() && cooling_.front().ready_ms <= now_ms) {
      Free(cooling_.front().address, cooling_.front().bytes);
      cooling_.pop_front();
    }
  }
  void Free(uint32_t address, uint32_t bytes) {
    auto next = free_.lower_bound(address);
    if (next != free_.begin()) {
      auto before = std::prev(next);
      if (before->first + before->second == address) {
        address = before->first;
        bytes += before->second;
        free_.erase(before);
      }
    }
    if (next != free_.end() && address + bytes == next->first) {
      bytes += next->second;
      free_.erase(next);
    }
    free_.emplace(address, bytes);
  }

  std::map<uint32_t, uint32_t> free_;            // address -> bytes, never touching each other
  std::unordered_map<uint32_t, uint32_t> used_;  // address -> bytes
  std::deque<Cooling> cooling_;                  // given back, in the order they came
  uint64_t capacity_ = 0, held_ = 0, peak_ = 0, early_ = 0;
  uint64_t ask_again_ms_ = 0;  // no chunk request before this
  uint64_t reuse_delay_ms_;
  bool best_fit_;
  uint32_t chunks_ = 0;
  bool refused_ = false;  // the last chunk request was refused
};

}  // namespace forza::fm4_stream_textures
