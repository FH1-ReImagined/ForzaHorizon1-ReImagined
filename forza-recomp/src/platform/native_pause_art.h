#pragma once

#include <string>
#include <string_view>

namespace forza::native_pause_art {

struct Art {
  const char* path;  // Relative to FH1's Media/UI/Textures. The UI loader expects .tga.
  float aspect;     // Aspect of the visible part of the texture.
  bool photo;
  float u = 0, v = 0, du = 1, dv = 1;
};
// tools/native_playlist_logo.py packs the project mark ahead of the wordmark.
inline constexpr Art kReimaginedMark{R"(UI4\Native_Menu\playlist_brand.tga)",
    387.f / 240, false, 1.f / 512, 6.f / 128, 187.f / 512, (187.f * 240 / 387) / 128};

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
    {"forza_live", {R"(UI4\Native_Menu\social_world.tga)", 1, false}},
    {"playlist_race", {R"(UI4\Common\BUTTON_ICON_RACE.tga)", 1, false}},
    {"playlist_zone", {R"(UI4\Common\BUTTON_ICON_TRACK.tga)", 1, false}},
    {"playlist_trap", {R"(UI4\Common\BUTTON_ICON_HOT_LAP.tga)", 1, false}},
    {"playlist_challenge", {R"(UI4\Common\BUTTON_ICON_CHALLENGE.tga)", 1, false}},
    {"playlist_check", {R"(UI4\Common\POP_Checkmark.tga)", 1, false}},
    {"live_playlist", {R"(Horizon\Loading\BGLoadingImages\Image1.tga)", 16.f / 9, true}},
    {"live_boards", {R"(Horizon\Loading\BGLoadingImages\Image4.tga)", 16.f / 9, true}},
    {"message_center", {R"(UI4\Native_Menu\message_center.tga)", 224.f/148, false, 16.f/256,54.f/256,224.f/256,148.f/256}},
    {"photo_mode", {R"(UI4\Common\BUTTON_ICON_PHOTO.tga)", 140.f / 93, false,
                    12.f / 164, 34.f / 164, 140.f / 164, 93.f / 164}},
    // The drone is a flying camera: FH1's DVR camera glyph, whole.
    {"drone_mode", {R"(UI4\HUD\DVR_BUTTON_CAMERA.tga)", 1, false}},
    {"festival_progress", {R"(Horizon\Loading\BGLoadingImages\Image1.tga)", 16.f / 9, true}},
    {"driver_stats", {R"(Horizon\Loading\BGLoadingImages\Image2.tga)", 16.f / 9, true}},
    {"native_multiplayer", {R"(Horizon\Loading\BGLoadingImages\Image4.tga)", 16.f / 9, true}},
    {"coop_challenges", Postcard(R"(Horizon\EventHubs\hub_01.tga)")},
    {"difficulty", {R"(Horizon\Loading\BGLoadingImages\Image10.tga)", 16.f / 9, true}},
    {"graphics", {R"(Horizon\Loading\BGLoadingImages\Image5.tga)", 16.f / 9, true}},
    {"audio", {R"(Horizon\Loading\BGLoadingImages\Image1.tga)", 16.f / 9, true}},
    {"controls", {R"(Horizon\Loading\BGLoadingImages\Image3.tga)", 16.f / 9, true}},
    {"hud", {R"(Horizon\Loading\BGLoadingImages\Image2.tga)", 16.f / 9, true}},
    {"video", {R"(Horizon\Loading\BGLoadingImages\Image9.tga)", 16.f / 9, true}},
    {"garage", {R"(Horizon\Icons\CarouselIcons\GarageLarge.tga)", 1, false, .22f, 8.f / 240, .56f, 224.f / 240}},
    {"autoshow", {R"(UI4\Native_Menu\autoshow.tga)", 1, false}},
    {"change_car", {R"(UI4\Native_Menu\change_car.tga)", 1, false}},
    {"car_packs", {R"(UI4\Native_Menu\garage.tga)", 1, false}},
    {"my_cars", {R"(UI4\Native_Menu\change_car.tga)", 1, false}},
    {"car_tuning", {R"(UI4\Native_Menu\tune_car.tga)", 1, false}},
    {"friends", {R"(Horizon\Loading\BGLoadingImages\Image4.tga)", 16.f / 9, true}},
    {"social_welcome", {R"(Horizon\Loading\BGLoadingImages\Image4.tga)", 16.f / 9, true}},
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

// Retail SponsorLogoTile textures are 128 x 64. Brand labels may contain
// spaces or hyphens even when the texture filename does not.
inline const Art* SponsorLogo(std::string_view sponsor) {
  static constexpr Entry logos[] = {
      {"adidas", {R"(UI4\Native_Menu\sponsor_adidas.tga)", 2, false}},
      {"bondurant", {R"(UI4\Native_Menu\sponsor_bondurant.tga)", 2, false}},
      {"bose", {R"(UI4\Native_Menu\sponsor_bose.tga)", 2, false}},
      {"diesel", {R"(UI4\Native_Menu\sponsor_diesel.tga)", 2, false}},
      {"edifice", {R"(UI4\Native_Menu\sponsor_edefice.tga)", 2, false}},
      {"casioedifice", {R"(UI4\Native_Menu\sponsor_edefice.tga)", 2, false}},
      {"gopro", {R"(UI4\Native_Menu\sponsor_gopro.tga)", 2, false}},
      {"gshock", {R"(UI4\Native_Menu\sponsor_gshock.tga)", 2, false}},
      {"casiogshock", {R"(UI4\Native_Menu\sponsor_gshock.tga)", 2, false}},
      {"hks", {R"(UI4\Native_Menu\sponsor_hks.tga)", 2, false}},
      {"horizon", {R"(UI4\Native_Menu\sponsor_horizonlogo.tga)", 2, false}},
      {"krashmax", {R"(UI4\Native_Menu\sponsor_krashmax.tga)", 2, false}},
      {"nike", {R"(UI4\Native_Menu\sponsor_nike.tga)", 2, false}},
      {"nixon", {R"(UI4\Native_Menu\sponsor_nixon.tga)", 2, false}},
      {"oakley", {R"(UI4\Native_Menu\sponsor_oakley.tga)", 2, false}},
      {"pioneer", {R"(UI4\Native_Menu\sponsor_pioneer.tga)", 2, false}},
      {"puma", {R"(UI4\Native_Menu\sponsor_puma.tga)", 2, false}},
      {"redbull", {R"(UI4\Native_Menu\sponsor_redbull.tga)", 2, false}},
      {"rockstar", {R"(UI4\Native_Menu\sponsor_rockstar.tga)", 2, false}},
      {"rockstarenergy", {R"(UI4\Native_Menu\sponsor_rockstar.tga)", 2, false}},
      {"zooyork", {R"(UI4\Native_Menu\sponsor_zooyork.tga)", 2, false}},
  };
  std::string key;
  for (char c : sponsor) {
    if (c >= 'A' && c <= 'Z') c = char(c + 'a' - 'A');
    if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) key += c;
  }
  for (const auto& logo : logos)
    if (logo.tile == key) return &logo.art;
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
