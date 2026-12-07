#pragma once
#include "menu_model.h"
#include <map>

namespace forza::native_car_packs {

struct Car {
  std::string model, make, year, classification, thumbnail;
};
struct Pack {
  std::string name;
  std::vector<Car> cars;
};

class Browser {
public:
  std::vector<Pack> packs;
  bool open = false;
  size_t pack_page = 0, car_page = 0;
  std::optional<size_t> selected;
  std::map<std::string, std::string> captions, artwork;
  static constexpr size_t per_page = 4;
  static std::string PackId(size_t index) { return "pack_item_" + std::to_string(index); }

  void Sort() {
    std::stable_sort(packs.begin(),packs.end(),[](const Pack& a,const Pack& b) {
      if ((a.cars.size()==1)!=(b.cars.size()==1)) return a.cars.size()>1;
      return a.name<b.name;
    });
  }

  std::string Back() {
    if (selected) {
      const auto focus = PackId(*selected);
      selected.reset();
      car_page = 0;
      return focus;
    }
    open = false;
    return "car_packs";
  }
  std::string Select(std::string_view id) {
    if (id == "car_packs") {
      open = !packs.empty();
      pack_page = car_page = 0;
      selected.reset();
      return PackId(0);
    }
    if (id == "packs_back") return Back();
    if (id == "packs_previous" || id == "packs_next") {
      auto& page = selected ? car_page : pack_page;
      const size_t count = selected ? packs[*selected].cars.size() : packs.size();
      if (id == "packs_previous" && page) --page;
      if (id == "packs_next" && (page+1)*per_page < count) ++page;
      if (!selected) return PackId(page*per_page);
      return (page+1)*per_page < count ? "packs_next" : "packs_previous";
    }
    for (size_t i=0; i<packs.size(); ++i) if (id == PackId(i)) {
      selected = i;
      car_page = 0;
      return packs[i].cars.size()>per_page ? "packs_next" : "packs_back";
    }
    return {};
  }

  void Apply(std::vector<menu::Page>& pages) {
    if (!open || packs.empty()) return;
    auto page = std::ranges::find(pages, "cars", &menu::Page::id);
    if (page == pages.end()) return;
    page->tiles.clear();
    captions.clear();
    artwork.clear();
    const size_t offset = (selected ? car_page : pack_page)*per_page;
    const size_t count = selected ? packs[*selected].cars.size() : packs.size();
    for (size_t i=offset; i<std::min(count,offset+per_page); ++i) {
      const auto& pack = packs[selected.value_or(i)];
      const auto& car = selected ? pack.cars[i] : pack.cars.front();
      const auto id = selected ? "pack_car_" + std::to_string(i) : PackId(i);
      const std::string label = selected ? car.model : pack.name;
      captions[id] = selected ? car.year + "  ·  " + car.make + "\n" + car.classification :
        std::to_string(pack.cars.size()) + (pack.cars.size()==1 ? " car" : " cars") + "\n" + car.make + " " + car.model;
      artwork[id] = car.thumbnail;
      const size_t slot = i-offset;
      page->tiles.push_back({id,label,{64.+584*(slot%2),166.+162*(slot/2),568,146},selected ? "" : id});
    }
    const std::string back = selected ? packs[*selected].name : "CAR PACKS";
    page->tiles.push_back({"packs_back",back,{64,490,568,80},"packs_back"});
    captions["packs_back"] = selected ? "Back to pack list" : "Back to Cars";
    // One navigation tile suffices on an end page. Intermediate pages use
    // the same cells for both directions, including when four cars fill the grid.
    if (count>per_page) {
      // Back is also on the controller's B button. Keep all six native tile slots.
      if (offset && offset+per_page<count) page->tiles.pop_back();
      const double start = offset && offset+per_page<count ? 64. : 648.;
      const std::string position = std::to_string(offset/per_page+1)+" / "+std::to_string((count+per_page-1)/per_page);
      if (offset) {
        page->tiles.push_back({"packs_previous","PREVIOUS",{start,490,568,80},"packs_previous"});
        captions["packs_previous"]=position+"  ·  "+back;
      }
      if (offset+per_page<count) {
        page->tiles.push_back({"packs_next","NEXT",{648,490,568,80},"packs_next"});
        captions["packs_next"]=position+"  ·  "+back;
      }
    }
  }
};
} // namespace forza::native_car_packs
