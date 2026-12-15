#pragma once
#include "fh1_menu_components.h"

namespace forza::native_pause_backdrop {
// FH1 sorts presentation owners by context and signed layer offset. Leave
// the stock player bar and footer at the pause layer, above these two quads.
inline constexpr int kLayerOffset = -1;

// 82F219E8 caches UIContract.BACKGROUND_EFFECT in owner+0x50. The private
// garage presentation has no authored property. H_STATISTICS requests 1.
inline constexpr uint32_t kStatisticsEffect=1;
struct SceneBlurRequest {
  std::optional<uint32_t> previous;
  template<class Get,class Set>
  void SetVisible(bool show,Get get,Set set) {
    if(show && !previous){
      previous=get();set(kStatisticsEffect);
    }else if(!show && previous){
      set(*previous);previous.reset();
    }
  }
};

struct Surface {
  uint32_t node=0,material=0;
  explicit operator bool() const {return node && material;}
};

struct Backdrop {
  Surface veil,vignette;
  bool visible=false;
  SceneBlurRequest blur;

  template<class Show>
  void SetVisible(bool show,Show&& change) {
    visible=show && (veil || vignette);
    if(veil)change(veil.node,visible);
    if(vignette)change(vignette.node,visible);
  }

  template<class Show>
  void Release(Show&& change) {
    SetVisible(false,change);
    veil={};vignette={};
  }

  template<class Draw>
  void Paint(uint32_t width,uint32_t height,Draw&& draw) const {
    if(!visible)return;
    const auto bounds=fh1_menu_components::BackdropBounds(width,height);
    if(veil)draw(veil,bounds,0x080a0du,8.f,blur.previous?23.f:43.f);
    if(vignette)draw(vignette,bounds,0x050608u,7.f,blur.previous?35.f:58.f);
  }
};
}
