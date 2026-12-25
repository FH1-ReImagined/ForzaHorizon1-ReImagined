#include "../src/platform/fh1_map_regions.h"
#include <array>
#include <cassert>
#include <limits>

using namespace forza::fh1_map_regions;

namespace {
void Word(std::vector<uint8_t>& data, uint32_t value) {
  for (int shift : {24,16,8,0}) data.push_back(uint8_t(value >> shift));
}
std::vector<uint8_t> SyntheticNav() {
  std::vector<uint8_t> data;
  for (uint32_t value : {0x0E177551u,4u,1u,1u,5u,0u,1u,1u,10u,8u}) Word(data, value);
  for (Point point : std::array<Point,4>{{{0,0},{3,0},{3,3},{0,3}}}) {
    Word(data,0); Word(data,std::bit_cast<uint32_t>(point.x));
    Word(data,0); Word(data,std::bit_cast<uint32_t>(point.z));
    data.resize(data.size()+16);
  }
  for (uint32_t value : {5,0,1,0, /* segment */
                         0,1,2,3,0, /* ordered nodes */
                         0,0, /* property */ 0,0 /* string offsets */}) Word(data,value);
  for (char c : "area_type") data.push_back(c);
  for (char c : "redrock") data.push_back(c);
  Word(data,0x0E177551);
  return data;
}
}
int main() {
  const auto file = SyntheticNav();
  const auto regions = Parse(file);
  assert(regions.size()==1 && regions.front().environment==110);
  assert(Find(regions,1,1)==110 && Find(regions,0,1)==110 && Find(regions,3,3)==110);
  assert(!Find(regions,4,1) && !Find(regions,std::numeric_limits<double>::quiet_NaN(),1));
  const std::vector<Region> adjacent{regions.front(),{101,{{3,0},{6,0},{6,3},{3,3},{3,0}}}};
  assert(Find(adjacent,2.99,2)==110 && Find(adjacent,3,2)==110 && Find(adjacent,3.01,2)==101);
  const std::vector<Region> concave{{103,{{0,0},{3,0},{3,1},{1,1},{1,3},{0,3},{0,0}}}};
  assert(Find(concave,0.5,2)==103 && !Find(concave,2,2));
  for (size_t n=0;n<file.size();++n) assert(Parse(std::span(file).first(n)).empty());
  for (size_t offset : {0u,4u,12u,36u,40u+128u,40u+128u+16u,40u+128u+16u+20u}) {
    auto corrupt=file; corrupt[offset]=0xff; assert(Parse(corrupt).empty());
  }
  auto open=file; open[40+128+16+4*4+3]=1; assert(Parse(open).empty());
  auto other=file; other[other.size()-12]='X'; assert(Parse(other).empty());
}
