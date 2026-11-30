#pragma once

#include <string_view>

namespace forza::native_pause_art {

struct Art {
  const char* path;  // Relative to FH1's Media/UI/Textures. The UI loader expects .tga.
  float aspect;     // Aspect of the visible part of the texture.
  bool photo;
  float u = 0, v = 0, du = 1, dv = 1;
};

// The stock Colorado postcards have a 256 x 144 picture centered in a
// 512 x 256 atlas. Sample inside the picture so its transparent padding
// doesn't shrink the photo or let the game world show through a tile.
constexpr Art Postcard(const char* path) {
  return {path, 16.f / 9, true, .25f, 56.f / 256, .5f, 144.f / 256};
}

inline constexpr Art kClubMedal{
    R"(Horizon\DLC\CarChallenge\MedalHUDUnlock.tga)",1,false,.0625f,.0625f,.875f,.875f};

struct Entry {
  std::string_view tile;
  Art art;
};

// Use the assets present in the base game and TU4 even when the corresponding
// expansion isn't installed. FH1 owns the availability of each action.
inline constexpr Entry kArt[] = {
    {"horizon_rally", {R"(Horizon\Loading\BGLoadingImages\Image14.tga)", 16.f / 9, true}},
    {"thousand_club", {R"(Horizon\Loading\BGLoadingImages\Image10.tga)", 16.f / 9, true}},
    {"message_center", {R"(Horizon\Icons\MessageIcon.tga)", 53.f / 31, false, 6.f / 64, 16.f / 64, 53.f / 64, 31.f / 64}},
    {"photo_mode", {R"(UI4\Common\BUTTON_ICON_PHOTO.tga)", 140.f / 93, false,
                    12.f / 164, 34.f / 164, 140.f / 164, 93.f / 164}},
    {"festival_progress", {R"(Horizon\Loading\BGLoadingImages\Image1.tga)", 16.f / 9, true}},
    {"driver_stats", {R"(Horizon\Loading\BGLoadingImages\Image2.tga)", 16.f / 9, true}},
    {"sponsor_challenges", {R"(Horizon\Loading\BGLoadingImages\Image6.tga)", 16.f / 9, true}},
    {"native_multiplayer", {R"(Horizon\Loading\BGLoadingImages\Image4.tga)", 16.f / 9, true}},
    {"coop_challenges", Postcard(R"(Horizon\EventHubs\hub_01.tga)")},
    {"difficulty", {R"(Horizon\Loading\BGLoadingImages\Image10.tga)", 16.f / 9, true}},
    {"graphics", {R"(Horizon\Loading\BGLoadingImages\Image5.tga)", 16.f / 9, true}},
    {"audio", {R"(Horizon\Loading\BGLoadingImages\Image1.tga)", 16.f / 9, true}},
    {"controls", {R"(UI4\Options\OPT_Controller_Clean.tga)", 410.f / 250, false}},
    {"hud", {R"(Horizon\Loading\BGLoadingImages\Image2.tga)", 16.f / 9, true}},
    {"video", {R"(Horizon\Loading\BGLoadingImages\Image9.tga)", 16.f / 9, true}},
    {"garage", {R"(Horizon\Icons\CarouselIcons\GarageLarge.tga)", 1, false, .22f, 8.f / 240, .56f, 224.f / 240}},
    {"autoshow", {R"(UI4\Native_Menu\autoshow.tga)", 1, false}},
    {"change_car", {R"(UI4\Native_Menu\change_car.tga)", 1, false}},
    {"my_cars", {R"(UI4\Native_Menu\change_car.tga)", 1, false}},
    {"car_tuning", {R"(UI4\Native_Menu\tune_car.tga)", 1, false}},
    {"friends", {R"(Horizon\Loading\BGLoadingImages\Image4.tga)", 16.f / 9, true}},
    {"free_roam", Postcard(R"(Horizon\Location\Colorado.tga)")},
    {"create_game", Postcard(R"(Horizon\EventHubs\hub_02.tga)")},
    {"friend_list_0", {R"(UI4\Native_Menu\social_friends.tga)", 1, false}},
    {"friend_list_1", {R"(UI4\Native_Menu\social_requests.tga)", 1, false}},
    {"friend_list_2", {R"(UI4\Native_Menu\social_search.tga)", 1, false}},
    {"friend_list_3", {R"(UI4\Native_Menu\social_block.tga)", 1, false}},
    {"friend_search", {R"(UI4\Native_Menu\social_search.tga)", 1, false}},
    {"friend_find", {R"(UI4\Native_Menu\social_search.tga)", 1, false}},
    {"session_leave", {R"(UI4\Common\BUTTON_ICON_QUIT.tga)", 1, false}},
    {"friend_requests", {R"(UI4\Native_Menu\social_requests.tga)", 1, false}},
    {"chat", {R"(UI4\Native_Menu\social_chat.tga)", 1, false}},
    {"social_connection", {R"(UI4\Native_Menu\social_connection.tga)", 1, false}},
    {"server_connection", {R"(UI4\Native_Menu\social_connection.tga)", 1, false}},
    {"social_account", {R"(UI4\Native_Menu\social_connection.tga)", 1, false}},
    {"social_help", {R"(UI4\Native_Menu\social_connection.tga)", 1, false}},
    {"session_join", {R"(UI4\Native_Menu\social_friends.tga)", 1, false}},
    {"session_invite", {R"(UI4\Native_Menu\social_requests.tga)", 1, false}},
};

constexpr const Art* Find(std::string_view tile) {
  for (const auto& entry : kArt) {
    if (entry.tile == tile) return &entry.art;
  }
  return nullptr;
}

// A caption symbol sits beside the title when a photo already owns the art slot.
inline const Art* SocialSymbol(std::string_view id) {
  constexpr static Art world{R"(UI4\Native_Menu\social_world.tga)",1,false};
  constexpr static Art game{R"(UI4\Native_Menu\social_game.tga)",1,false};
  if (id=="friends" || id=="friend_lists") return Find("friend_list_0");
  if (id=="free_roam") return &world;
  if (id=="create_game") return &game;
  return nullptr;
}

}  // namespace forza::native_pause_art
