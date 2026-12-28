// Run on Darwin to exercise its append-mode FILE* semantics with the SDK's XSH reader.
#include <rex/graphics/shader_store_file.h>

#include <algorithm>
#include <cassert>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <unistd.h>

using rex::graphics::shader_store_file::Prepare;

constexpr std::array<uint32_t, 2> kHeader{0x48534558, 0x19122020};
struct Record { uint32_t ucode_dword_count; };
constexpr std::array<uint32_t, 2> kRecord{1, 0xabcddcba};

int main() {
  char path[] = "/tmp/fh1-shader-store-XXXXXX";
  const int fd = mkstemp(path);
  assert(fd >= 0);
  close(fd);
  size_t truncations = 0;
  auto truncate = [&](FILE* f, uint64_t length) {
    ++truncations;
    return fflush(f) == 0 && ftruncate(fileno(f), length) == 0 && fseek(f, 0, SEEK_END) == 0;
  };
  size_t loaded = 0;
  auto prepare = [&](FILE* f) {
    loaded = 0;
    return Prepare<Record>(f, kHeader, [&](const Record&, const std::vector<uint32_t>& words) {
      if (words.size() != 1 || words.front() != kRecord[1]) return false;
      ++loaded;
      return true;
    }, truncate);
  };

  for (size_t pass = 0; pass < 3; ++pass) {
    FILE* f = fopen(path, "a+b");
    assert(f && prepare(f) && loaded == pass && truncations == 1);
    assert(fwrite(kRecord.data(), sizeof(kRecord), 1, f) == 1);
    fclose(f);
  }
  FILE* f = fopen(path, "a+b");
  assert(f && fwrite("x", 1, 1, f) == 1);
  assert(prepare(f) && loaded == 3 && truncations == 2);
  assert(prepare(f) && loaded == 3 && truncations == 2);
  const Record oversized{UINT32_MAX};
  assert(fwrite(&oversized, sizeof(oversized), 1, f) == 1);
  assert(prepare(f) && loaded == 3 && truncations == 3);
  assert(prepare(f) && loaded == 3 && truncations == 3);
  fclose(f);
  unlink(path);

  // Force a genuine stdio read error at the header, then after a valid header.
  struct Reader { int offset, fail_at; };
  for (int fail_at : {0, int(sizeof(kHeader))}) {
    Reader reader{0, fail_at};
    FILE* broken = funopen(&reader, [](void* cookie, char* dest, int count) {
      auto& r = *static_cast<Reader*>(cookie);
      if (r.offset == r.fail_at) { errno = EIO; return -1; }
      const int n = std::min(count, r.fail_at - r.offset);
      std::memcpy(dest, reinterpret_cast<const char*>(kHeader.data()) + r.offset, n);
      r.offset += n;
      return n;
    }, nullptr, [](void* cookie, fpos_t offset, int origin) -> fpos_t {
      auto& r = *static_cast<Reader*>(cookie);
      if (origin == SEEK_END) offset += sizeof(kHeader) + sizeof(kRecord);
      else if (origin == SEEK_CUR) offset += r.offset;
      if (offset < 0 || offset > fpos_t(sizeof(kHeader) + sizeof(kRecord))) return -1;
      return r.offset = int(offset);
    }, nullptr);
    assert(broken && !prepare(broken) && ferror(broken) && truncations == 3);
    fclose(broken);
  }
  int pipe_fds[2];
  assert(pipe(pipe_fds) == 0);
  close(pipe_fds[1]);
  FILE* unseekable = fdopen(pipe_fds[0], "rb");
  assert(unseekable && !prepare(unseekable) && truncations == 3);
  fclose(unseekable);
}
