// Draw social notices, selectors and keyboards with the disc's own FH1 font
// samples. The CUI manager renders this independent presentation above its
// normal stack, including stock modal screens. Input stays with the caller.
// tu_address_map: TU4 addresses
#include "../platform/fh1_menu_widgets.h"
#include "../platform/native_social_layout.h"
#include "../platform/native_social_footer.h"
#include <rex/logging.h>
#include <atomic>
#include <limits>

#if FORZA_TU4
#define SocialUiUpdate sub_82F21C58
#define OriginalUiUpdate __imp__sub_82F21C58
#define SocialUiRemove sub_82F2F828
#define OriginalUiRemove __imp__sub_82F2F828
#else
#define SocialUiUpdate sub_82E60048
#define OriginalUiUpdate __imp__sub_82E60048
#define SocialUiRemove sub_82E6DAF0
#define OriginalUiRemove __imp__sub_82E6DAF0
#endif
extern "C" REX_FUNC(OriginalUiUpdate);
extern "C" REX_FUNC(OriginalUiRemove);

namespace forza {
namespace {
using namespace fh1_menu_widgets;
constexpr uint32_t kUiManager=UiAddr(0x832DF000,0x833CAAC0);
constexpr size_t kMaxLabels=32;
struct Canvas {
  Donor donor;
  std::vector<uint32_t> labels;
  std::array<uint32_t,kMaxLabels> font_property{};
  uint32_t display_font=0, navigation_font=0;
  std::vector<uint32_t> mesh,material;
};
struct State {
  Canvas page, editor;
  uint64_t parent_revision=0;
  bool editor_failed=false;
  std::chrono::steady_clock::time_point editor_started{};
  native_pause_backdrop::SceneBlurRequest keyboard_blur;
  social_footer::Footer footer;
  std::chrono::steady_clock::time_point footer_started{};
  bool footer_failed=false, releasing_footer=false;
  uint32_t anchor=0;
  uint64_t revision=0;
  uint32_t host=0;
  uint32_t disc_presentation=0;
  uint8_t disc_suppression=0;
  bool releasing=false;
};
State state;
std::atomic<bool> ready=false;
// Zero means that no current frame has reached the native renderer. An odd
// value marks a binding failure, an even value a successfully applied frame.
std::atomic<uint64_t> display=0;
uint32_t failed_anchor=0;
std::chrono::steady_clock::time_point load_started{};

struct Top {uint32_t screen=0; int32_t layer=std::numeric_limits<int32_t>::min();};
Top UpperScreen(uint8_t* base,uint32_t manager) {
  Top top;
  // CUIManager's intrusive list at +0x24 contains native screen owners, with
  // each list entry's payload at +8 (same traversal as its deferred removal).
  const auto head=Read(base,manager+0x24);
  if (!head) return top;
  unsigned visits=0;
  for (auto node=Read(base,head);node && node!=head && visits++<256;node=Read(base,node)) {
    const auto screen=Read(base,node+8);
    if (!screen || screen==state.page.donor.owner || screen==state.editor.donor.owner || screen==state.footer.donor.owner || !Read(base,screen+8) ||
        GuestPtr(base,screen+0x4d)[0] || !GuestPtr(base,screen+0x144)[0]) continue;
    const auto layer=int32_t(Read(base,screen+0x110));
    if (layer>=top.layer) top={screen,layer};
  }
  return top;
}

void Release(Native& ui) {
  if (state.releasing) return;
  state.releasing=true;
  display.store(0);
  SetOwnerSceneBlur(ui.base,state.page.donor.owner,state.keyboard_blur,false);
  if (state.disc_presentation)
    ui.Call(UiAddr(0x82F2A298,0x82FEB480),{state.disc_presentation,state.disc_suppression});
  state.footer.Release(ui);
  state.editor.donor.Release(ui);
  state.page.donor.Release(ui);
  state={};
}

// FONTTEST's 32 native text actors consist of eight samples of each Horizon
// family. The disc scene supplies untextured 100-unit Rectangle meshes beside
// the samples. It is separate from every shipping HUD, menu and popup.
bool Bind(Canvas& canvas,Native& ui) {
  auto& d=canvas.donor;
  canvas.labels=Descendants(ui.base,d.root,Hash("Text"));
  const auto materials=Descendants(ui.base,d.root,Hash("Material167"));
  if (canvas.labels.size()<kMaxLabels || materials.size()<32) return false;
  std::reverse(canvas.labels.begin(),canvas.labels.end());
  canvas.labels.resize(kMaxLabels);
  // The first eight samples are FH1’s serif horizon_a. Prefer the unitalicized
  // horizon_d and horizon_b samples used by stock menu labels.
  std::rotate(canvas.labels.begin(),canvas.labels.begin()+16,canvas.labels.end());
  std::rotate(canvas.labels.begin()+8,canvas.labels.begin()+24,canvas.labels.end());
  // Preserve both authored string-pool entries before normalizing the samples.
  // Horizon D is the menu heading. Horizon B is the smaller navigation face.
  const auto hash=Read(ui.base,UiAddr(0x834BE6C8,0x835B4120));
  const auto property=[&](uint32_t node){return ui.Call(UiAddr(0x82F2DDC8,0x82FEF130),{node,hash});};
  for(size_t i=0;i<canvas.labels.size();++i) canvas.font_property[i]=property(canvas.labels[i]);
  if(canvas.font_property[0]) {
    canvas.display_font=Read(ui.base,canvas.font_property[0]+4);
    canvas.navigation_font=canvas.font_property[8]?Read(ui.base,canvas.font_property[8]+4):canvas.display_font;
  }
  auto retained=canvas.labels;
  for (size_t i=0;i<32;++i) {
    const auto m=materials[materials.size()-1-i];
    const auto mesh=Read(ui.base,m+12);
    if (!mesh) return false;
    canvas.mesh.push_back(mesh); canvas.material.push_back(m); retained.push_back(mesh);
  }
  return d.Isolate(ui,retained);
}
void ResetParentTransforms(Canvas& canvas,Native& ui,uint32_t node) {
  const auto& d=canvas.donor;
  unsigned depth=0;
  for (auto p=Read(ui.base,node+12);p && p!=d.root && depth++<64;p=Read(ui.base,p+12)) {
    ui.Position(d.presentation,p,0,0); ui.Scale(d.presentation,p,1,1);
    ui.RotationZ(d.presentation,p,0); ui.Opacity(d.presentation,p,100);
    const auto object=Read(ui.base,p+4);
    if (object && Read(ui.base,object+4)==p) Write(ui.base,object+0x14,0);
  }
}
void Place(Canvas& canvas,Native& ui,uint32_t node,float x,float y,float z) {
  const auto p=canvas.donor.presentation;
  ui.Position(p,node,x-640,360-y);
  ui.RotationZ(p,node,0);
  ui.Scalar(p,node,"position.z",z);
  const auto wrapper=Read(ui.base,node+4);
  if (wrapper && Read(ui.base,wrapper+4)==node) {
    Write(ui.base,wrapper+0x14,std::bit_cast<uint32_t>(z));
    GuestPtr(ui.base,wrapper+0xfb)[0]|=0x20;ui.Dirty(p,node);
  }
}
void ActorVisible(Canvas& canvas,Native& ui,uint32_t actor,bool show) {
  const auto wrapper=Read(ui.base,actor+4);
  if (!wrapper || Read(ui.base,wrapper+4)!=actor) return;
  // FONTTEST animates the family groups’ inherited opacity. Keep the scene’s
  // effective opacity coherent with the visibility of its retained actors.
  GuestPtr(ui.base,wrapper+0xfc)[0]=uint8_t(show);
  Write(ui.base,wrapper+0xe0,show?0x3f800000:0);
  Write(ui.base,wrapper+0xe4,show?0x3f800000:0);
  GuestPtr(ui.base,wrapper+0xfb)[0]|=0x80;
  ui.Dirty(canvas.donor.presentation,actor);
}
void Surface(Canvas& canvas,Native& ui,size_t i,const social_hud_layout::Surface& face) {
  const auto node=canvas.mesh[i],p=canvas.donor.presentation;
  const auto& rect=face.rect;
  // The original Rectangle is 100 units wide and has its pivot at left-center.
  Place(canvas,ui,node,rect.x,rect.CenterY(),face.depth);
  ui.Scale(p,node,rect.width/100,rect.height/100);
  ui.Color(p,canvas.material[i],face.color);
  ui.Opacity(p,node,face.opacity);
}
void Caption(Canvas& canvas,Native& ui,size_t i,const social_hud_layout::Caption& caption) {
  const auto& d=canvas.donor;
  const auto node=canvas.labels[i];
  const auto property=canvas.font_property[i];
  const auto font=caption.navigation_font?canvas.navigation_font:canvas.display_font;
  if(property && canvas.font_property[0] && Read(ui.base,property+4)!=font)
    ui.Call(UiAddr(0x82F316B8,0x82FF2748),{d.access,node,property,font});
  const auto& rect=caption.rect;
  const auto alignment=uint32_t(caption.align);
  Place(canvas,ui,node,rect.x+float(alignment)*rect.width/2,rect.CenterY(),-10);
  ui.Scale(d.presentation,node,1,1);
  ui.TextStyle(d.access,d.presentation,node,float(caption.size),rect.width/1200.f,rect.height/720.f,
               alignment);
  ui.Color(d.presentation,node,caption.color,true);
  // FH1 treats an ASCII opening brace as a formatting directive and discards
  // text up through the next closing brace. Its own Horizon font contains a
  // matching full-width glyph, so literal chat and caret text stay readable.
  auto literal=caption.text;
  for(size_t at=0;(at=literal.find('{',at))!=std::string::npos;at+=3)
    literal.replace(at,1,"｛");
  ui.Text(d.presentation,node,literal);
}
void Paint(Canvas& canvas,Native& ui,const social_hud_layout::Sheet& sheet) {
  auto& d=canvas.donor;
  d.Tick(ui,[&] {
    for (const auto node:canvas.mesh) ResetParentTransforms(canvas,ui,node);
    for (const auto node:canvas.labels) ResetParentTransforms(canvas,ui,node);
    for (const auto node:d.retained_ancestry) ActorVisible(canvas,ui,node,true);
    for (const auto node:d.hidden) ActorVisible(canvas,ui,node,false);
    for(size_t i=0;i<canvas.mesh.size();++i) {
      const bool shown=i<sheet.surfaces.size();
      ui.Show(d.presentation,canvas.mesh[i],shown);
      ActorVisible(canvas,ui,canvas.mesh[i],shown);
      if(shown) Surface(canvas,ui,i,sheet.surfaces[i]);
    }
    for(size_t i=0;i<canvas.labels.size();++i) {
      const bool shown=i<sheet.captions.size();
      ui.Show(d.presentation,canvas.labels[i],shown);
      ActorVisible(canvas,ui,canvas.labels[i],shown);
      if(shown) Caption(canvas,ui,i,sheet.captions[i]);
    }
  });
  ui.Call(UiAddr(0x82F2A2A0,0x82FEB488),{d.presentation,1});
}
void Draw(Canvas& canvas,Native& ui,const SocialHudFrame& frame,uint32_t footer_layer) {
  const auto panel=social_hud_layout::Arrange(frame);
  auto sheet=social_hud_layout::Compose(frame,panel,state.host!=0);
  const auto& foot=sheet.footer;
  if(state.footer.donor.Ready()) state.footer.donor.Layer(ui,footer_layer);
  const bool native_footer=!frame.hints.empty() && state.footer.donor.Ready() &&
      state.footer.Draw(ui,frame.hints,foot.x,foot.y,foot.width,foot.height,footer_layer,frame.keyboard_hints);
  const auto& plates=state.footer.Plates();
  if(native_footer && !frame.keyboard && !plates.empty()) {
    if(sheet.surfaces.size()+plates.size()<=canvas.mesh.size()) {
      for(const auto& plate:plates)
        sheet.Face({plate.x,plate.y,plate.width,plate.height},fh1_menu_components::pause_colors::ink,14,94);
    } else {
      const auto& first=plates.front();
      const auto& last=plates.back();
      sheet.Face({first.x,first.y,last.x+last.width-first.x,first.height},
                 fh1_menu_components::pause_colors::ink,14,94);
    }
  } else if(foot.height>0 && !native_footer) {
    if(!frame.keyboard) sheet.Face(foot,fh1_menu_components::pause_colors::ink,14,96);
    const auto text=frame.hints.empty()?frame.footer:social_footer::Fallback(frame.hints);
    sheet.Text(social_hud_layout::TextBounds(foot,16,44),text,18,
               fh1_menu_components::pause_colors::paper_white);
  }
  Paint(canvas,ui,sheet);
  state.revision=frame.revision;
}
void Update(PPCContext& ctx,uint8_t* base,uint32_t manager) {
  if (!manager || manager!=Read(base,kUiManager) || !Read(base,manager+12)) return;
  const auto frame=NativeSocialHudSnapshot();
  if (!frame && !failed_anchor && !state.page.donor.preloader && ready.load(std::memory_order_relaxed)) return;
  auto top=UpperScreen(base,manager);
  const bool disc_child=top.screen && top.screen==disc_social_pause.load() && frame && PauseChild(*frame);
  const uint32_t host=disc_child ? top.screen : frame && PauseChild(*frame) ? social_pause_host.load() : 0;
  // Parent nested social screens to the pause itself. Tile owners change
  // visibility when its page changes and cannot own a keyboard or picker.
  if (host) top.screen=host;
  if (failed_anchor!=top.screen) failed_anchor=0;
  ready.store(top.screen && !failed_anchor,std::memory_order_relaxed);
  if (!frame || !top.screen) {
    SetOwnerSceneBlur(base,state.page.donor.owner,state.keyboard_blur,false);
    if (state.page.donor.preloader) {Native ui(ctx,base);if(ui) Release(ui);}
    display.store(0);
    return;
  }
  if (failed_anchor) {display.store(frame->revision*2+1);return;}
  const uint32_t parent_layer=uint32_t(std::min<int64_t>(int64_t(top.layer)+1,INT32_MAX));
  const uint32_t layer=uint32_t(std::min<int64_t>(int64_t(parent_layer)+bool(frame->underlay),INT32_MAX));
  const uint32_t footer_layer=uint32_t(std::min<int64_t>(int64_t(layer)+1,INT32_MAX));
  const bool footer_pending=!frame->hints.empty() && !state.footer_failed && !state.footer.donor.Ready();
  const bool wants_editor=frame->underlay && NativeSocialCanvasAvailable() && !state.editor_failed;
  const bool editor_ready=wants_editor && state.editor.donor.Ready();
  if (state.host==host && state.page.donor.Ready() && state.revision==frame->revision && !footer_pending &&
      (!wants_editor || (editor_ready && state.parent_revision==frame->underlay->revision &&
                         Read(base,state.editor.donor.owner+0x110)==layer)) &&
      Read(base,state.page.donor.owner+0x110)==(editor_ready?parent_layer:layer) &&
      (!state.footer.donor.Ready() || Read(base,state.footer.donor.owner+0x110)==footer_layer)) return;
  Native ui(ctx,base);
  if (!ui) {
    SetOwnerSceneBlur(base,state.page.donor.owner,state.keyboard_blur,false);
    ready.store(false);
    failed_anchor=top.screen;
    display.store(frame->revision*2+1);
    return;
  }
  auto fail=[&] {
    failed_anchor=top.screen;
    ready.store(false);
    Release(ui);
    display.store(frame->revision*2+1);
  };
  if (state.page.donor.preloader && state.host!=host) Release(ui);
  state.host=host;
  auto& donor=state.page.donor;
  if (!donor.preloader) {
    state.anchor=top.screen;
    load_started=std::chrono::steady_clock::now();
    donor.Start(ui,"game:\\media\\ui\\scenes\\ui4\\FONTTEST.bgf");
  }
  if (!donor.Ready() && donor.Poll(ui,state.anchor,{},1,"FONTTEST")) {
    if (Bind(state.page,ui)) {
      REXLOG_DEBUG("Native Social HUD: attached {} native labels",state.page.labels.size());
    } else {
      REXLOG_WARN("Native Social HUD: FONTTEST label or panel binding unavailable");
      fail();return;
    }
  }
  if (donor.status==Donor::Status::Failed || (!donor.Ready() &&
      std::chrono::steady_clock::now()-load_started>std::chrono::seconds(3))) {
    REXLOG_WARN("Native Social HUD: FH1 could not load FONTTEST");
    fail();return;
  }
  if (!donor.Ready()) return;
  auto& editor=state.editor;
  if (wants_editor) {
    if (!editor.donor.preloader) {
      state.editor_started=std::chrono::steady_clock::now();
      editor.donor.Start(ui,R"(game:\media\ui\scenes\ui4\FontKeys.bgf)");
    }
    if (!editor.donor.Ready() && editor.donor.Poll(ui,state.anchor,{},2,"FONTKEYS",true))
      state.editor_failed=!Bind(editor,ui);
    if (editor.donor.status==Donor::Status::Failed || (!editor.donor.Ready() &&
        std::chrono::steady_clock::now()-state.editor_started>std::chrono::seconds(3)))
      state.editor_failed=true;
  }
  const bool stacked=wants_editor && !state.editor_failed && editor.donor.Ready();
  const bool stack_changed=editor.donor.visible!=stacked;
  if (stack_changed && !stacked) editor.donor.SetVisible(ui,false);
  if (stacked) {
    editor.donor.Layer(ui,layer);
    // Keep the original page below the newer editor presentation. SetVisible
    // resumes the donor's font animation, so only call it before a fresh paint.
    if (state.parent_revision!=frame->underlay->revision) {
      donor.SetVisible(ui,true);
      const auto& page=*frame->underlay;
      Paint(state.page,ui,social_hud_layout::Compose(page,social_hud_layout::Arrange(page),host!=0));
      state.parent_revision=page.revision;
    }
  } else state.parent_revision=0;
  const uint32_t page_layer=stacked?parent_layer:layer;
  const bool relayer=Read(base,donor.owner+0x110)!=page_layer;
  donor.Layer(ui,page_layer);
  auto& footer=state.footer;
  bool footer_arrived=false;
  if (stack_changed && stacked && footer.donor.Ready()) {
    // The game registers native drawables in insertion order as well as layer
    // order. An existing footer must follow the newly registered keyboard.
    state.releasing_footer=true;
    footer.Release(ui);
    state.releasing_footer=false;
  }
  if(!frame->hints.empty() && !state.footer_failed && !footer.donor.Ready()) {
    if(!footer.donor.preloader) {
      state.footer_started=std::chrono::steady_clock::now();
      footer.Start(ui);
    }
    footer_arrived=footer.Poll(ui,state.anchor);
    state.footer_failed=footer.donor.status==Donor::Status::Failed ||
        (!footer_arrived && std::chrono::steady_clock::now()-state.footer_started>std::chrono::seconds(3));
  }
  if(footer.donor.preloader && (frame->hints.empty() || state.footer_failed)) {
    state.releasing_footer=true;
    footer.Release(ui);
    state.releasing_footer=false;
  }
  if(state.revision!=frame->revision || footer_arrived || relayer || stack_changed ||
      (footer.donor.Ready() && Read(base,footer.donor.owner+0x110)!=footer_layer)) {
    auto& active=stacked?editor:state.page;
    active.donor.SetVisible(ui,true);
    if (disc_child && (!frame->keyboard || frame->underlay) && !state.disc_presentation) {
      // Hide just the retail pause's drawing. FH1 retains its input target
      // and its selected row so Back can restore the original list in place.
      state.disc_presentation=Read(base,host+8);
      state.disc_suppression=GuestPtr(base,state.disc_presentation+0x370)[0];
      ui.Call(UiAddr(0x82F2A298,0x82FEB480),{state.disc_presentation,1});
    }
    SetOwnerSceneBlur(base,donor.owner,state.keyboard_blur,disc_child || (!host && frame->keyboard.has_value()));
    Draw(active,ui,*frame,footer_layer);
  }
  display.store(frame->revision*2);
}
} // namespace

SocialHudDisplay NativeSocialHudDisplayState(SocialHudOwner owner) {
  const auto frame=NativeSocialHudSnapshot();
  if (!frame || frame->owner!=owner) return SocialHudDisplay::Waiting;
  const auto observed=display.load();
  if (observed/2!=frame->revision || !observed) return SocialHudDisplay::Waiting;
  return (observed&1)?SocialHudDisplay::Failed:SocialHudDisplay::Drawn;
}
bool NativeSocialRendererReady() {return ready.load(std::memory_order_relaxed);}
} // namespace forza

extern "C" REX_FUNC(SocialUiUpdate) {
  const auto manager=ctx.r3.u32;
  OriginalUiUpdate(ctx,base);
  forza::Update(ctx,base,manager);
}
extern "C" REX_FUNC(SocialUiRemove) {
  using namespace forza;
  const auto screen=ctx.r4.u32;
  if (screen && disc_social_pause.load()==screen) disc_social_pause.store(0);
  if (screen && failed_anchor==screen) failed_anchor=0;
  const bool background_removed=screen && screen==state.editor.donor.owner;
  const bool footer_removed=screen==state.footer.donor.owner && !state.releasing_footer;
  if (state.page.donor.preloader && !state.releasing && screen &&
      (screen==state.anchor || screen==state.page.donor.owner || background_removed || footer_removed)) {
    const bool removed_here=screen==state.page.donor.owner || background_removed || footer_removed;
    fh1_menu_widgets::Native ui(ctx,base);
    if (ui) { Release(ui);if (removed_here) return; }
  }
  OriginalUiRemove(ctx,base);
}
