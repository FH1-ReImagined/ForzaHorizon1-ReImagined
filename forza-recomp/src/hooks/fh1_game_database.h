// Localized column reads from FH1 TU4's loaded game database.
// tu_address_map: TU4 addresses
#pragma once
#include "../platform/guest_memory.h"
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <cstring>
#include <initializer_list>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace forza::fh1_game_database {
// Guest scratch: +0 the recordset and text slots, +16 a column name (the game's string),
// +256 the column name's characters, +512 the SQL.
constexpr uint32_t kScratchSize = 4096;
constexpr uint32_t kColumn = 256, kSql = 512;

inline uint32_t Read(uint8_t* base, uint32_t address) {
  const auto* p = GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
inline bool Plausible(uint32_t address) { return address >= 0x10000 && address < 0xF0000000; }

class Guest {
 public:
  Guest(const PPCContext& context, uint8_t* memory, uint32_t scratch)
      : ctx(context), base(memory), scratch(scratch) {}
  uint32_t Call(uint32_t function, std::initializer_list<uint32_t> args) {
    PPCFunc* fn = function ? rex::runtime::ResolveIndirectFunction(function) : nullptr;
    if (!fn) return 0;
    unsigned i = 3;
    for (uint32_t value : args) {
      switch (i++) {
        case 3: ctx.r3.u64 = value; break;
        case 4: ctx.r4.u64 = value; break;
        case 5: ctx.r5.u64 = value; break;
        case 6: ctx.r6.u64 = value; break;
        case 7: ctx.r7.u64 = value; break;
      }
    }
    fn(ctx, base);
    return ctx.r3.u32;
  }
  uint32_t Virtual(uint32_t object, uint32_t offset, std::initializer_list<uint32_t> args) {
    if (!Plausible(object)) return 0;
    const uint32_t table = Read(base, object);
    return Plausible(table) ? Call(Read(base, table + offset), args) : 0;
  }
  uint32_t Put(uint32_t offset, std::string_view text) {
    std::memcpy(GuestPtr(base, scratch + offset), text.data(), text.size());
    GuestPtr(base, scratch + offset)[text.size()] = 0;
    return scratch + offset;
  }
  PPCContext ctx;
  uint8_t* base;
  uint32_t scratch;
};

// The game's UTF-16 (big-endian) text as UTF-8, on one line.
inline std::string Utf8(uint8_t* base, uint32_t chars) {
  std::string out;
  if (!Plausible(chars)) return out;
  for (unsigned i = 0; i < 160; ++i) {
    const auto* p = GuestPtr(base, chars + 2 * i);
    uint32_t c = uint32_t(p[0]) << 8 | p[1];
    if (!c) break;
    if (c >= 0xD800 && c <= 0xDBFF) {
      const auto* q = GuestPtr(base, chars + 2 * i + 2);
      const uint32_t low = uint32_t(q[0]) << 8 | q[1];
      if (low < 0xDC00 || low > 0xDFFF) return {};
      c = 0x10000 + ((c - 0xD800) << 10) + (low - 0xDC00);
      ++i;
    } else if (c >= 0xDC00 && c <= 0xDFFF) {
      return {};
    }
    if (c < 32 || c == 127) c = ' ';
    if (c < 0x80) {
      out += char(c);
    } else if (c < 0x800) {
      out += char(0xC0 | c >> 6); out += char(0x80 | (c & 63));
    } else if (c < 0x10000) {
      out += char(0xE0 | c >> 12); out += char(0x80 | (c >> 6 & 63)); out += char(0x80 | (c & 63));
    } else {
      out += char(0xF0 | c >> 18); out += char(0x80 | (c >> 12 & 63));
      out += char(0x80 | (c >> 6 & 63)); out += char(0x80 | (c & 63));
    }
  }
  // Names only: one line, no surrounding or doubled spaces.
  std::string clean;
  for (char c : out)
    if (c != ' ' || (!clean.empty() && clean.back() != ' ')) clean += c;
  while (!clean.empty() && clean.back() == ' ') clean.pop_back();
  return clean;
}

enum class Kind { kText, kNumber, kRaw };
struct Column { const char* name; Kind kind; };

// Localized and raw getters take explicit row indices. FH1's integer getter
// reads the first row; multi-row callers cast numeric columns to TEXT and
// request kRaw to preserve the selected row.
using Rows = std::vector<std::vector<std::string>>;
inline Rows QueryRows(Guest& g, const std::string& sql,
                      std::initializer_list<Column> columns, uint32_t limit) {
  if (!g.scratch || sql.size() >= kScratchSize - kSql) return {};
  if (limit>1) {
    for (const auto& column : columns) if (column.kind==Kind::kNumber) return {};
  }
  const uint32_t services = Read(g.base, 0x833CAAE4);
  const uint32_t holder = Plausible(services) ? g.Call(0x82F1E918, {services}) : 0;
  const uint32_t database = Plausible(holder) ? Read(g.base, holder) : 0;
  if (!Plausible(database)) return {};
  if (!Plausible(Read(g.base,database))) return {};
  const uint32_t slots = g.scratch, key = g.scratch + 16;
  std::memset(GuestPtr(g.base, slots), 0, 48);
  g.Virtual(database, 0x20, {slots, database, g.Put(kSql, sql)});
  const uint32_t records = Read(g.base, slots);
  Rows rows;
  const int32_t count = Plausible(records) ? int32_t(g.Virtual(records, 0xB8, {records})) : 0;
  for (uint32_t index=0; index<limit && int32_t(index)<count; ++index) {
    const uint32_t table = Read(g.base, records);
    auto& row = rows.emplace_back();
    for (const Column& column : columns) {
      g.Call(0x82480600, {key, g.Put(kColumn, column.name)});
      std::string value;
      if (column.kind == Kind::kText) {
        g.Call(Read(g.base, table + 0x4C), {slots + 4, records, index, key, 0});
        const uint32_t text = Read(g.base, slots + 4);
        if (Plausible(text)) value = Utf8(g.base, g.Virtual(text, 0x1C, {text}));
        g.Call(0x824CEAB0, {slots + 4});
      } else if (column.kind == Kind::kNumber) {
        value = std::to_string(int32_t(g.Call(Read(g.base, table + 0x94), {records, key})));
      } else {
        // The raw getter returns the game's std::string: 16 bytes inline or a pointer, then
        // its length and capacity.
        const uint32_t s = g.Call(Read(g.base, table + 0x44), {records, index, key, 0});
        const uint32_t length = Plausible(s) ? Read(g.base, s + 16) : 0;
        const uint32_t capacity = Plausible(s) ? Read(g.base, s + 20) : 0;
        const uint32_t chars = capacity < 16 ? s : Read(g.base, s);
        if (Plausible(chars) && length <= 4096 && length <= capacity)
          for (uint32_t i = 0; i < length; ++i) {
            const char c = char(GuestPtr(g.base, chars + i)[0]);
            if (c < 32 || c > 126) { value.clear(); break; }
            value += c;
          }
      }
      g.Call(0x82441428, {key, 1, 0});
      row.push_back(std::move(value));
    }
  }
  g.Call(0x824CEAB0, {slots + 4});
  g.Call(0x824CEAB0, {slots});
  return rows;
}

inline std::optional<std::vector<std::string>> Query(Guest& g, const std::string& sql,
                                               std::initializer_list<Column> columns) {
  auto rows=QueryRows(g,sql,columns,1);
  if(rows.empty()) return std::nullopt;
  return std::move(rows.front());
}


inline std::string EnvironmentName(Guest& g, uint32_t id) {
  auto row = Query(g, "SELECT ShortDisplayName AS name FROM Environments WHERE Id = " +
                      std::to_string(id), {{"name", Kind::kText}});
  return row ? std::move(row->front()) : std::string{};
}
}  // namespace forza::fh1_game_database
