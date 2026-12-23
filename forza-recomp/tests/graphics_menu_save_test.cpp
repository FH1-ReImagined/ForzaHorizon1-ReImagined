// What a Save of the Graphics screen stores (#1092): only the changed rows, merged into the file an
// earlier Save left. Standalone: g++ -std=c++17 graphics_menu_save_test.cpp
#include "../src/platform/graphics_menu_save.h"

#include <cstdio>
#include <cstdlib>
#include <string>
#include <tuple>
#include <vector>

using namespace forza::graphics_menu::save;

namespace {
int failures = 0;
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    ++failures;
  }
}
// The screen's rows as a fresh visit shows them: a VR start's 72 fps and DLSS's render scale 2
// came from the command line.
std::vector<Row> Opened() {
  return {{"output", "1440p"}, {"upscaler", "quality"}, {"resolution_scale", "2"}, {"frame_rate", "72"},
          {"vsync", "true"}, {"anisotropic_override", "5"}, {"anti_aliasing", "integrated"},
          {"motion_blur", "true"}, {"world_car_detail", "high"}};
}
std::vector<Row> With(std::vector<Row> rows, const std::string& key, const std::string& value) {
  for (auto& row : rows)
    if (row.key == key) row.value = value;
  return rows;
}
std::string Settings(const std::string& text) {
  const auto read = ReadSettingsFile(text);
  if (!read) return "damaged";
  std::string out;
  for (const auto& entry : *read) out += entry.key + "=" + entry.value + ";";
  return out;
}
}  // namespace

int main() {
  const auto opened = Opened();

  // A refused rebuild: a DLSS start failure names the likely causes without claiming one; other
  // refusals keep the renderer's text. The request is the one the screen sends.
  const std::string dlss_failed =
      "NVIDIA DLSS could not start. It needs a GeForce RTX card and a current NVIDIA driver; the game log "
      "has the reason. The previous settings are back.";
  const std::string init_failed = "error: initialization failed; previous settings restored";
  for (const char* mode : {"quality", "balanced", "dlss", "dlaa"})
    Check(RebuildFailureMessage(init_failed, std::string("7 2560 1440 1 ") + mode) == dlss_failed,
          "every DLSS mode and DLAA get the DLSS text");
  const std::string other_failed =
      "The renderer could not start these settings; the game log has the reason. The previous settings are back.";
  for (const char* mode : {"off", "smaa", "fsr3_quality", "fsr3_native", "fsr1_quality", ""})
    Check(RebuildFailureMessage(init_failed, std::string("7 2560 1440 1 ") + mode) == other_failed,
          "other modes' failure says so in plain words");
  Check(RebuildFailureMessage("error: unsupported graphics settings", "7 2560 1440 1 quality") ==
            "error: unsupported graphics settings",
        "another DLSS refusal keeps the renderer's text");
  Check(RebuildFailureMessage(init_failed, "quality") == other_failed, "a request without fields has no mode");
  for (const char* status : {"error: could not finish pending GPU work",
                             "error: live graphics currently requires standard 16:9 host rendering",
                             "error: reconstruction and recovery failed; return to native rendering"})
    Check(RebuildFailureMessage(status, "7 2560 1440 1 off") == status, "the other renderer texts stay as they are");

  // DLSS that did not start in this run, from the renderer's status for the launcher (#1181): only
  // while the session is still on a DLSS or DLAA mode, and only when the game then draws natively.
  const std::string init_status = "error: NVIDIA DLSS initialization failed; continuing with native rendering. See the game log.";
  const std::string scale_status = "error: NVIDIA DLSS output/scale or render-target path is incompatible; continuing with native rendering.";
  const std::string stopped_status = "error: NVIDIA reconstruction stopped. This session uses bilinear scaling; turn DLSS off and restart for native rendering. See the game log.";
  for (const char* mode : {"quality", "balanced", "dlss", "dlaa"}) {
    Check(DlssDidNotStart(init_status, mode), "a DLSS start whose runtime failed");
    Check(DlssDidNotStart(scale_status, mode), "a DLSS start whose output, scale or render-target path did not fit");
  }
  for (const char* mode : {"off", "smaa", "fsr3_quality", "fsr3_native", ""})
    Check(!DlssDidNotStart(init_status, mode), "a failed live rebuild in another mode is not a failed DLSS start");
  Check(!DlssDidNotStart(stopped_status, "quality"), "DLSS that stopped scales the frame up: not the native state");
  for (const char* status : {"ready: quality active: 1706x960 -> 2560x1440", "", "error: AMD FSR 3 initialization failed; continuing with native rendering. See the game log."})
    Check(!DlssDidNotStart(status, "quality"), "a running DLSS or another backend's status does not");

  // A note is added only when the message still fits the screen's 240 characters.
  Check(WithNote("Settings saved.", " Long note.", " Short.") == "Settings saved. Long note.", "the note when it fits");
  Check(WithNote(std::string(200, 'x'), std::string(60, 'n'), " Short.") == std::string(200, 'x') + " Short.",
        "the short note when only it fits");
  Check(WithNote(std::string(239, 'x'), " Long note.", " Short.") == std::string(239, 'x'), "no note when neither fits");

  // An output the renderer can't rebuild at (#1194): said before the renderer refuses it.
  const std::string no_720p =
      "Output 1280 x 720 can't change live: the renderer rebuilds at 1920 x 1080, 2560 x 1440 and 3840 x 2160 only. "
      "Choose it in the launcher (Resolution preset).";
  for (const char* mode : {"off", "fsr3_native", "smaa", "fsr3_quality"})
    Check(LiveOutputProblem("720p", "1280 x 720", mode, false, true) == no_720p, "1280 x 720 is never live on Linux or Windows");
  Check(LiveOutputProblem("720p", "1280 x 720", "off", true, true).empty(), "macOS rebuilds 1280 x 720 with Game MSAA");
  Check(LiveOutputProblem("720p", "1280 x 720", "fsr3_native", true, true) ==
            "At 1280 x 720 only Game MSAA without upscaling can change live. Choose an Output of 1920 x 1080 or more "
            "first, or make this change in the launcher.",
        "macOS 1280 x 720 with FSR Native AA");
  for (const char* output : {"1080p", "1440p", "4k"})
    for (const bool macos : {false, true})
      Check(LiveOutputProblem(output, "x", "fsr3_native", macos, true).empty(), "1080p, 1440p and 4K rebuild everywhere");
  Check(LiveOutputProblem("1600x900", "1600x900", "off", false, true).find("Output 1600x900 can't change live") == 0,
        "a launcher size picked again is named");
  const std::string kept_720p =
      "This change needs a rebuild, and at Output 1280 x 720 the renderer can't do one: pick an Output of 1920 x 1080 "
      "or more first, or change it in the launcher (Resolution preset).";
  Check(LiveOutputProblem("720p", "1280 x 720", "off", false, false) == kept_720p,
        "the start's 1280 x 720 with another row needing the rebuild says so");
  for (const auto& text : {no_720p, kept_720p, LiveSceneScaleProblem("8")})
    Check(WithNote("Saved the rest. " + text, " Motion blur changes at the next start.",
                   " Motion blur: at the next start.").find("Motion blur") != std::string::npos,
          "the refusal with the saved rest and a Motion blur note fits the screen");
  Check(no_720p.size() <= 240, "the text fits the screen's text limit");
  Check(dlss_failed.size() <= 240, "the DLSS text fits the screen's text limit");

  // A value a row does not offer is added as it is (DLSS from forza.toml without the runtime), and
  // it never runs in that start.
  const std::vector<std::string> upscalers{"off", "fsr3_quality", "fsr3_balanced", "fsr3_performance"};
  for (const auto& [value, label] :
       {std::pair{"quality", "DLSS Quality (not running)"}, std::pair{"balanced", "DLSS Balanced (not running)"},
        std::pair{"dlss", "DLSS Performance (not running)"}, std::pair{"fsr1_quality", "FSR 1 Quality (not running)"},
        std::pair{"metalfx_spatial", "MetalFX Spatial (not running)"}}) {
    const auto missing = MissingChoice(upscalers, value);
    Check(missing && missing->value == value && missing->label == label, "a mode the row does not offer is named");
  }
  auto missing = MissingChoice({"game", "fsr3_native"}, "dlaa");
  Check(missing && missing->label == "NVIDIA DLAA (not running)", "DLAA on the Anti-aliasing row");
  missing = MissingChoice({"game"}, "smaa");
  Check(missing && missing->label == "SMAA 1x (not running)", "SMAA where the row does not offer it");
  missing = MissingChoice(upscalers, "custom_mode");
  Check(missing && missing->value == "custom_mode" && missing->label == "Unknown (not running)",
        "an unknown value gets a fixed label, not its own text");
  missing = MissingChoice(upscalers, std::string(1000, 'x'));
  Check(missing && missing->label == "Unknown (not running)", "a long unknown value never becomes the label");
  Check(!MissingChoice(upscalers, "fsr3_quality"), "an offered value adds nothing");
  Check(!MissingChoice(upscalers, ""), "an empty value adds nothing");

  // A rebuild asks for what the game draws with: a kept (not running) value counts as off.
  Check(RequestedMode("quality", true, "integrated", false) == "off", "kept DLSS asks for off");
  Check(RequestedMode("off", false, "dlaa", true) == "off", "kept DLAA asks for off");
  Check(RequestedMode("fsr3_quality", false, "integrated", false) == "fsr3_quality", "a real upscaler is asked for");
  Check(RequestedMode("off", false, "smaa", false) == "smaa", "a real anti-aliasing is asked for");
  Check(RequestedMode("off", false, "game", false) == "off", "Game MSAA asks for off");
  Check(RequestedMode("quality", false, "integrated", false) == "quality", "offered DLSS is asked for");

  // The Save message stays until the cursor moves or a row changes.
  Check(KeepSaveMessage(true, false), "a shown message stays on an idle frame");
  Check(!KeepSaveMessage(true, true), "it gives way when the cursor moves or a row changes");
  Check(!KeepSaveMessage(false, false), "without a message the help is shown");

  // One row changed: only that row, not the forced 72 fps nor the render scale.
  auto changed = ChangedRows(opened, With(opened, "motion_blur", "false"));
  Check(changed.size() == 1 && changed[0].key == "motion_blur" && changed[0].value == "false",
        "one changed row is the only row stored");
  Check(ChangedRows(opened, opened).empty(), "an untouched screen stores nothing");

  // Changed and changed back before Save: not a change.
  Check(ChangedRows(opened, With(With(opened, "frame_rate", "90"), "frame_rate", "72")).empty(),
        "a row changed and changed back is not stored");

  // A row the player did change is stored even when it now equals a forced value elsewhere.
  changed = ChangedRows(opened, With(opened, "frame_rate", "60"));
  Check(changed.size() == 1 && changed[0].key == "frame_rate" && changed[0].value == "60",
        "a forced row the player changed is stored");

  // Rows that follow another row (Upscaling Off turns Anti-aliasing to the game's): both changed.
  changed = ChangedRows(opened, With(With(opened, "upscaler", "off"), "anti_aliasing", "game"));
  Check(changed.size() == 2 && changed[0].key == "upscaler" && changed[1].key == "anti_aliasing",
        "dependent rows changed together are both stored, in screen order");

  // A row the screen could not store when it opened (an output it cannot apply) counts as changed.
  auto without_output = opened;
  without_output.erase(without_output.begin());
  changed = ChangedRows(without_output, opened);
  Check(changed.size() == 1 && changed[0].key == "output", "a row missing from the baseline is a change");

  // Rows an earlier Save applied but could not write are written by the next one.
  changed = ChangedRows(opened, With(opened, "vsync", "false"), {"frame_rate"});
  Check(changed.size() == 2 && changed[0].key == "frame_rate" && changed[0].value == "72" &&
            changed[1].key == "vsync",
        "unsaved rows are carried to the next Save");

  // No file yet: only the changed rows.
  bool damaged = true;
  auto text = MergeSettingsFile("", {{"motion_blur", "false"}}, &damaged);
  Check(!damaged, "no file is not damaged");
  Check(text == "{\n  \"version\": 1,\n  \"settings\": {\n    \"motion_blur\": \"false\"\n  }\n}\n",
        "a first Save writes the version and only its row");
  Check(MergeSettingsFile("", {}).empty(), "nothing to write without a change or a file");

  // A second Save of another row merges; a row saved again takes the new value in its place.
  text = MergeSettingsFile(text, {{"frame_rate", "90"}});
  Check(Settings(text) == "\"motion_blur\"=\"false\";\"frame_rate\"=\"90\";", "a second Save keeps the first");
  text = MergeSettingsFile(text, {{"motion_blur", "true"}});
  Check(Settings(text) == "\"motion_blur\"=\"true\";\"frame_rate\"=\"90\";",
        "a row saved again is replaced in place");

  // The file an older build wrote (every row) keeps every row this Save did not change.
  const std::string full =
      "{\n  \"version\": 1,\n  \"settings\": {\n    \"output\": \"1440p\",\n    \"upscaler\": \"off\",\n"
      "    \"resolution_scale\": \"2\",\n    \"frame_rate\": \"120\",\n    \"vsync\": \"true\"\n  }\n}\n";
  text = MergeSettingsFile(full, {{"vsync", "false"}, {"motion_blur", "false"}}, &damaged);
  Check(!damaged && Settings(text) ==
            "\"output\"=\"1440p\";\"upscaler\"=\"off\";\"resolution_scale\"=\"2\";\"frame_rate\"=\"120\";"
            "\"vsync\"=\"false\";\"motion_blur\"=\"false\";",
        "an older full file keeps its other rows");

  // The launcher's rewrite (compact JSON, the rows it kept: ReGPU's FSR 1) and values that are not
  // strings or are escaped stay as they were written.
  text = MergeSettingsFile(
      "{\"version\":1,\"settings\":{\"upscaler\":\"fsr1_quality\",\"anti_aliasing\":\"integrated\","
      "\"x\":[1,{\"y\":null}],\"n\":-1.5e3,\"s\":\"a\\\"b\\u00e9\"}}",
      {{"frame_rate", "60"}}, &damaged);
  Check(!damaged && Settings(text) ==
            "\"upscaler\"=\"fsr1_quality\";\"anti_aliasing\"=\"integrated\";\"x\"=[1,{\"y\":null}];"
            "\"n\"=-1.5e3;\"s\"=\"a\\\"b\\u00e9\";\"frame_rate\"=\"60\";",
        "the launcher's compact file and its kept rows survive");

  // A damaged file: what the launcher could not read either is replaced by this Save's rows.
  for (const char* bad : {"{\n  \"version\": 1,\n  \"settings\": {\n    \"vsync\": \"tr", "not json", "",
                          "{\"version\":2,\"settings\":{\"vsync\":\"true\"}}",
                          "{\"version\":\"1\",\"settings\":{\"vsync\":\"true\"}}",
                          "{\"version\":1.0,\"settings\":{\"vsync\":\"true\"}}",
                          "{\"version\":1,\"settings\":[\"vsync\"]}", "{\"version\":1}",
                          "{\"version\":1,\"settings\":{}} trailing", "[1]",
                          "\xEF\xBB\xBF{\"version\":1,\"settings\":{}}",
                          "{\"version\":1,\"settings\":{\"a\":\"\x01\"}}",
                          "{\"version\":1,\"settings\":{\"a\":01}}"}) {
    const std::string existing(bad);
    text = MergeSettingsFile(existing, {{"vsync", "false"}}, &damaged);
    Check(damaged == !existing.empty(), "a damaged file is reported");
    Check(Settings(text) == "\"vsync\"=\"false\";", "a damaged file holds only this Save's rows");
  }
  std::string deep = "{\"version\":1,\"settings\":{\"a\":";
  for (int i = 0; i < 100000; ++i) deep += "[";
  text = MergeSettingsFile(deep, {{"vsync", "false"}}, &damaged);
  Check(damaged && Settings(text) == "\"vsync\"=\"false\";", "deep nesting is damaged, not a crash");

  // Repeated keys: the last one is what Python's json reads; the changed row replaces both.
  text = MergeSettingsFile("{\"version\":1,\"version\":1,\"settings\":{\"vsync\":\"true\",\"vsync\":\"false\"}}",
                           {{"vsync", "true"}}, &damaged);
  Check(!damaged && Settings(text) == "\"vsync\"=\"true\";\"vsync\"=\"true\";", "repeated keys are all replaced");

  // A value the screen would never offer is still written as valid JSON.
  text = MergeSettingsFile("", {{"output", "a\"b\\c\n"}});
  Check(Settings(text) == "\"output\"=\"a\\\"b\\\\c\\u000a\";", "values are escaped");

  // Upscaling and Anti-aliasing travel together (the launcher checks one against the other).
  // The sequence: Battery saver started the game with FSR 3 turned into FSR 1, so the screen shows
  // Upscaling Off; the player picks SMAA and Saves.
  std::vector<Row> battery{{"upscaler", "off"}, {"resolution_scale", "1"}, {"anti_aliasing", "game"},
                           {"motion_blur", "true"}};
  auto smaa = With(battery, "anti_aliasing", "smaa");
  changed = WithPairedRows(ChangedRows(battery, smaa), smaa);
  Check(changed.size() == 2 && changed[0].key == "upscaler" && changed[0].value == "off" &&
            changed[1].key == "anti_aliasing" && changed[1].value == "smaa",
        "an Anti-aliasing change is stored with the Upscaling row the screen shows");
  // A file an earlier build left with a lone anti_aliasing row (refused by the launcher, so kept):
  // the next Save of only Upscaling (FSR 3 Quality to Performance) replaces both.
  std::vector<Row> fsr3{{"upscaler", "fsr3_quality"}, {"resolution_scale", "1"},
                        {"anti_aliasing", "integrated"}, {"motion_blur", "true"}};
  auto performance = With(fsr3, "upscaler", "fsr3_performance");
  changed = WithPairedRows(ChangedRows(fsr3, performance), performance);
  text = MergeSettingsFile("{\"version\":1,\"settings\":{\"anti_aliasing\":\"smaa\"}}", changed);
  Check(Settings(text) == "\"anti_aliasing\"=\"integrated\";\"upscaler\"=\"fsr3_performance\";",
        "an Upscaling change replaces a stale lone Anti-aliasing row");
  changed = WithPairedRows(ChangedRows(fsr3, With(fsr3, "motion_blur", "false")), fsr3);
  Check(changed.size() == 1 && changed[0].key == "motion_blur", "other rows do not bring the pair");
  changed = WithPairedRows(ChangedRows(fsr3, fsr3, {"anti_aliasing"}), fsr3);
  Check(changed.size() == 2 && changed[0].key == "upscaler", "an unsaved Anti-aliasing row brings Upscaling");

  // Output goes with the pair when it is a row the Save may store, as the screen shows it.
  auto withOutput = Opened();
  changed = WithPairedRows(ChangedRows(withOutput, With(withOutput, "upscaler", "fsr3_quality")),
                           With(withOutput, "upscaler", "fsr3_quality"));
  Check(changed.size() == 3 && changed[0].key == "output" && changed[0].value == "1440p" &&
            changed[1].key == "upscaler" && changed[2].key == "anti_aliasing",
        "an Upscaling change brings Output and Anti-aliasing");
  changed = WithPairedRows(ChangedRows(withOutput, With(withOutput, "output", "4k")), With(withOutput, "output", "4k"));
  Check(changed.size() == 1 && changed[0].key == "output", "an Output change alone is stored alone");
  changed = WithPairedRows(ChangedRows(battery, smaa), smaa);
  Check(changed.size() == 2, "an Output the Save may not store does not come with the pair");

  // A merge that would be larger than the launcher reads keeps only this Save's rows.
  std::string many = "{\"version\":1,\"settings\":{";
  for (int i = 0; many.size() < kMaxFileBytes - 40; ++i) many += "\"k" + std::to_string(i) + "\":1,";
  many += "\"z\":1}}";
  Check(many.size() <= kMaxFileBytes && ReadSettingsFile(many), "a compact file just under the limit is read");
  text = MergeSettingsFile(many, {{"vsync", "false"}}, &damaged);
  Check(damaged && Settings(text) == "\"vsync\"=\"false\";", "a merge over 16384 bytes keeps only this Save's rows");
  // Numbers: 32 characters at most (Python's json refuses very long integers).
  Check(ReadSettingsFile("{\"version\":1,\"settings\":{\"n\":" + std::string(32, '9') + "}}").has_value(),
        "a 32-character number is read");
  Check(!ReadSettingsFile("{\"version\":1,\"settings\":{\"n\":" + std::string(33, '9') + "}}"),
        "a longer number is damaged");
  Check(!ReadSettingsFile("{\"version\":1,\"settings\":{\"n\":" + std::string(5000, '9') + "}}"),
        "a 5000-digit number is damaged");

  // The messages the screen shows.
  Check(LiveSceneScaleProblem("3").empty() && LiveSceneScaleProblem("1").empty() &&
            LiveSceneScaleProblem("9").empty() && LiveSceneScaleProblem("").empty(),
        "scales the renderer rebuilds bring no message");
  Check(LiveSceneScaleProblem("5") == "Render scale 5x from the launcher can't change live. With Upscaling Off "
                                     "and Anti-aliasing on Game MSAA, set MSAA scene resolution to 3x or lower "
                                     "first, or make this change in the launcher.",
        "Render scale 4x to 8x says what to do");
  Check(LiveSceneScaleProblem("8").size() <= 240, "the message fits the screen's text limit");
  Check(PresetRefusal({"MSAA scene resolution"}) ==
            "Nothing saved: MSAA scene resolution needs the Vulkan renderer, and a Quality preset is applied "
            "whole or not at all.",
        "a preset refusal names its row");
  Check(PresetRefusal({"Output resolution", "Upscaling", "MSAA scene resolution", "Anti-aliasing"}) ==
            "Nothing saved: Output resolution, Upscaling, MSAA scene resolution and Anti-aliasing need the "
            "Vulkan renderer, and a Quality preset is applied whole or not at all.",
        "a preset refusal names all its rows");
  Check(PresetRefusal({"Output resolution", "Upscaling", "MSAA scene resolution", "Anti-aliasing"}).size() <= 240,
        "the longest preset refusal fits the screen's text limit");

  // Files the launcher refuses for good are damaged: larger than it reads, or not UTF-8.
  std::string large = "{\"version\":1,\"settings\":{\"pad\":\"" + std::string(kMaxFileBytes, 'x') + "\"}}";
  text = MergeSettingsFile(large, {{"vsync", "false"}}, &damaged);
  Check(damaged && Settings(text) == "\"vsync\"=\"false\";", "a file over 16384 bytes is replaced");
  std::string limit = "{\"version\":1,\"settings\":{\"pad\":\"\"}}";
  limit.insert(limit.size() - 3, kMaxFileBytes - limit.size(), 'x');
  Check(limit.size() == kMaxFileBytes && ReadSettingsFile(limit), "a file of exactly 16384 bytes is read");
  for (const char* bad : {"\xC3", "\xC3\x28", "\xC0\xAF", "\xE0\x80\xAF", "\xED\xA0\x80", "\xF4\x90\x80\x80",
                          "\xF8\x88\x80\x80\x80", "\xFF", "\x80", "\xE2\x82"}) {
    text = MergeSettingsFile(std::string("{\"version\":1,\"settings\":{\"a\":\"") + bad + "\"}}",
                             {{"vsync", "false"}}, &damaged);
    Check(damaged && Settings(text) == "\"vsync\"=\"false\";", "a string that is not UTF-8 is damaged");
  }
  text = MergeSettingsFile("{\"version\":1,\"settings\":{\"a\":\"\xC3\xA9\xE2\x82\xAC\xF0\x9F\x98\x80\"}}",
                           {{"vsync", "false"}}, &damaged);
  Check(!damaged && Settings(text) == "\"a\"=\"\xC3\xA9\xE2\x82\xAC\xF0\x9F\x98\x80\";\"vsync\"=\"false\";",
        "valid UTF-8 is kept as it is");

  // Every prefix of the launcher's compact file and of the game's own output: damaged, except the
  // complete text (with or without its last newline).
  const auto trim = [](std::string value) {
    while (!value.empty() && (value.back() == '\n' || value.back() == ' ')) value.pop_back();
    return value;
  };
  const std::string compact =
      "{\"version\":1,\"settings\":{\"upscaler\":\"fsr1_quality\",\"anti_aliasing\":\"integrated\","
      "\"s\":\"a\\\"b\\u00e9\\\\\",\"n\":-1.5e3,\"x\":[true,false,null,{}]}}";
  const std::string own = MergeSettingsFile("", {{"motion_blur", "false"}, {"frame_rate", "90"}});
  for (const auto* whole : {&compact, &own}) {
    Check(ReadSettingsFile(*whole).has_value(), "the complete text is read");
    for (size_t length = 0; length < whole->size(); ++length) {
      const auto prefix = whole->substr(0, length);
      if (ReadSettingsFile(prefix).has_value() != (trim(prefix) == trim(*whole))) {
        std::fprintf(stderr, "prefix %zu of %zu: %s\n", length, whole->size(), prefix.c_str());
        Check(false, "every shorter prefix is damaged");
      }
    }
  }
  for (const char* cut : {"{\"version\":1,\"settings\":{\"a\":\"x\\", "{\"version\":1,\"settings\":{\"a\":\"\\u12",
                          "{\"version\":1,\"settings\":{\"a\":\"\\u12\"}}", "{\"version\":1,\"settings\":{\"a\":\"\\x\"}}",
                          "{\"version\":1,\"settings\":{\"a\":-}}", "{\"version\":1,\"settings\":{\"a\":1.}}",
                          "{\"version\":1,\"settings\":{\"a\":1e}}", "{\"version\":1,\"settings\":{\"a\":tru}}",
                          "{\"version\":1,\"settings\":{\"a\":[1,]}}", "{\"version\":1,\"settings\":{\"a\":1,}}"})
    Check(!ReadSettingsFile(cut), "a cut or broken token is damaged");

  // #1092 step 2: what a start takes from the file.
  {
    const auto start = ReadStartChoices(
        "{\"version\": 1, \"settings\": {\"output\": \"1440p\", \"frame_rate\": \"120\", \"upscaler\": \"quality\", "
        "\"vsync\": \"false\", \"world_car_detail\": \"ultra\", \"anti_aliasing\": \"integrated\", "
        "\"forza_hood_fov\": \"70\", \"anisotropic_override\": \"-1\", \"unknown_row\": \"x\"}}");
    std::string rows;
    for (const auto& row : start.rows) rows += row.key + "=" + row.value + ";";
    Check(!start.damaged && rows == "frame_rate=120;vsync=false;world_car_detail=ultra;forza_hood_fov=70;"
                                    "anisotropic_override=-1;",
          "a start takes the rows of one setting each, in the file's order");
    std::string render;
    for (const auto& row : start.render) render += row.key + "=" + row.value + ";";
    Check(render == "output=1440p;upscaler=quality;anti_aliasing=integrated;" && start.refused.empty(),
          "Output, Upscaling and Anti-aliasing are kept for the renderer's turn; an unknown row is ignored");
  }
  for (const auto& [key, value] : std::vector<std::pair<std::string, std::string>>{
           {"frame_rate", "50"}, {"frame_rate", "241"}, {"frame_rate", "0120"}, {"frame_rate", "1e2"},
           {"vsync", "maybe"}, {"vsync", "True"}, {"anisotropic_override", "6"}, {"anisotropic_override", "-2"},
           {"forza_cockpit_fov", "39"}, {"forza_cockpit_fov", "91"}, {"forza_bumper_fov", "-0"},
           {"world_shadow_filter", "ultra"}, {"world_lighting", "high"}, {"forza_performance_overlay", "on"},
           {"world_ambient_occlusion", ""}, {"world_car_detail", "\\u0068igh"}}) {
    const auto start = ReadStartChoices("{\"version\":1,\"settings\":{\"" + key + "\":\"" + value + "\"}}");
    Check(start.rows.empty() && start.refused.size() == 1 && !start.damaged,
          "a value the Graphics screen does not offer is refused");
  }
  for (const auto& [key, value] : std::vector<std::pair<std::string, std::string>>{
           {"frame_rate", "20"}, {"frame_rate", "40"}, {"frame_rate", "60"}, {"frame_rate", "240"},
           {"vsync", "true"}, {"anisotropic_override", "5"}, {"anisotropic_override", "0"},
           {"forza_chase_far_fov", "0"}, {"forza_chase_far_fov", "40"}, {"forza_chase_far_fov", "90"},
           {"world_shadow_filter", "softer"}, {"world_ambient_occlusion", "high"}, {"world_lighting", "realistic"},
           {"forza_performance_overlay", "graph"}, {"forza_hud_edges", "true"}, {"motion_blur", "false"},
           {"forza_minimap_camera", "true"}, {"forza_chase_near_fov", "55"}, {"forza_cockpit_fov", "62"}}) {
    const auto start = ReadStartChoices("{\"version\":1,\"settings\":{\"" + key + "\":\"" + value + "\"}}");
    Check(start.rows.size() == 1 && start.rows[0].value == value && start.refused.empty(),
          "every value the Graphics screen offers is taken");
  }
  Check(ReadStartChoices("{\"version\":1,\"settings\":{\"vsync\":\"\\u0074rue\"}}").refused ==
            std::vector<std::string>{"vsync=(not plain text)"},
        "an escaped value is refused, not passed on");
  Check(ReadStartChoices("{\"version\":1,\"settings\":{\"frame_rate\":120}}").refused ==
            std::vector<std::string>{"frame_rate=(not plain text)"},
        "a number where the game writes text is refused");
  {
    const auto twice = ReadStartChoices(
        "{\"version\":1,\"settings\":{\"frame_rate\":\"60\",\"vsync\":\"false\",\"frame_rate\":\"144\","
        "\"vsync\":\"no\"}}");
    Check(twice.rows.size() == 1 && twice.rows[0].key == "frame_rate" && twice.rows[0].value == "144" &&
              twice.refused == std::vector<std::string>{"vsync=no"},
          "a repeated row counts with its last value, as the launcher reads it");
  }
  for (const std::string& damaged : {std::string(), std::string("{\"version\":1,\"settings\":{\"frame_rate\":\"120\""),
                                    std::string("{\"version\":2,\"settings\":{\"frame_rate\":\"120\"}}"),
                                    "{\"version\":1,\"settings\":{\"frame_rate\":\"120\"}}" +
                                        std::string(kMaxFileBytes, ' ')}) {
    const auto start = ReadStartChoices(damaged);
    Check(start.damaged && start.rows.empty(), "a damaged, empty or oversized file gives a start nothing");
  }
  Check(SavedChoiceApplies(Origin::kDefault) && SavedChoiceApplies(Origin::kConfig),
        "a saved choice replaces the default and forza.toml");
  Check(!SavedChoiceApplies(Origin::kCommandLine) && !SavedChoiceApplies(Origin::kEnvironment) &&
            !SavedChoiceApplies(Origin::kRuntime),
        "the command line, a REX_ variable and the start's own values win");
  // A start whose command line forces 72 fps (VR) shows 72; a Save that changes another row stores
  // only that row, and the saved 120 comes back at the next start.
  {
    const std::string file = "{\"version\":1,\"settings\":{\"frame_rate\":\"120\",\"vsync\":\"false\"}}";
    const std::vector<Row> shown = {{"frame_rate", "72"}, {"vsync", "false"}, {"world_car_detail", "high"}};
    const auto saved = MergeSettingsFile(file, ChangedRows(shown, With(shown, "world_car_detail", "ultra")));
    const auto next = ReadStartChoices(saved);
    Check(next.rows.size() == 3 && next.rows[0].key == "frame_rate" && next.rows[0].value == "120" &&
              next.rows[2].value == "ultra",
          "a value forced for one start is not stored over the saved choice");
  }

  // #1092 step 2b: Output, Upscaling, MSAA scene resolution and Anti-aliasing at start.
  {
    for (const auto& [key, value] : std::vector<std::pair<std::string, std::string>>{
             {"output", "720p"}, {"output", "1080p"}, {"output", "1440p"}, {"output", "4k"},
             {"resolution_scale", "1"}, {"resolution_scale", "3"}, {"upscaler", "off"}, {"upscaler", "quality"},
             {"upscaler", "balanced"}, {"upscaler", "dlss"}, {"upscaler", "fsr3_quality"},
             {"upscaler", "fsr3_balanced"}, {"upscaler", "fsr3_performance"}, {"anti_aliasing", "game"},
             {"anti_aliasing", "integrated"}, {"anti_aliasing", "smaa"}, {"anti_aliasing", "dlaa"},
             {"anti_aliasing", "fsr3_native"}, {"upscaler", "fsr1_quality"}, {"upscaler", "fsr1_performance"}}) {
      const auto start = ReadStartChoices("{\"version\":1,\"settings\":{\"" + key + "\":\"" + value + "\"}}");
      Check(start.render.size() == 1 && start.render[0].value == value && start.refused.empty(),
            "every Output, Upscaling, MSAA and Anti-aliasing value the screen saves is read");
    }
    for (const auto& [key, value] : std::vector<std::pair<std::string, std::string>>{
             {"output", "1600x900"}, {"output", "8k"}, {"resolution_scale", "4"}, {"resolution_scale", "0"},
             {"upscaler", "fsr1_ultra"}, {"upscaler", "metalfx_spatial"}, {"upscaler", "smaa"},
             {"anti_aliasing", "msaa"}, {"anti_aliasing", ""}}) {
      const auto start = ReadStartChoices("{\"version\":1,\"settings\":{\"" + key + "\":\"" + value + "\"}}");
      Check(start.render.empty() && start.refused.size() == 1,
            "a value the Vulkan / Direct3D 12 screen does not save is refused");
    }
    const auto flags = [](const std::vector<Row>& saved, const RenderStart& start = {}) {
      const auto out = RenderStartFlags(saved, start);
      std::string text = out.reason.empty() ? "" : "keep: " + out.reason;
      for (const auto& row : out.set) text += row.key + "=" + row.value + ";";
      return text;
    };
    const auto keeps = [&](const std::vector<Row>& saved, const RenderStart& start = {}) {
      return flags(saved, start).rfind("keep: ", 0) == 0;
    };
    // The launcher's flags for the same file (fsr3.configure, antialiasing.configure_runtime, dlss.configure).
    Check(flags({{"output", "1440p"}, {"resolution_scale", "2"}}) == "resolution=1440p;resolution_scale=2;",
          "Output and MSAA scene resolution with upscaling off: the two settings");
    Check(flags({{"output", "1080p"}, {"upscaler", "off"}, {"anti_aliasing", "game"}}) ==
              "resolution=1080p;resolution_scale=1;",
          "upscaling off with Game MSAA keeps the start's scene scale");
    Check(flags({{"output", "1440p"}, {"upscaler", "fsr3_quality"}, {"anti_aliasing", "integrated"}}) ==
              "resolution=1440p;resolution_scale=2;fh1_output_width=2560;fh1_output_height=1440;"
              "fh1_upscaler=fsr3_quality;swap_post_effect=none;present_effect=fsr;",
          "FSR 3 as the launcher starts it");
    Check(flags({{"output", "4k"}, {"upscaler", "off"}, {"anti_aliasing", "smaa"}, {"resolution_scale", "1"}}) ==
              "resolution=4k;resolution_scale=3;fh1_output_width=3840;fh1_output_height=2160;fh1_upscaler=smaa;"
              "swap_post_effect=none;fh1_scene_720p_native_hud=true;fh1_native_scene_scale=3;",
          "SMAA as the launcher starts it, at the output's scale");
    Check(flags({{"output", "720p"}, {"upscaler", "off"}, {"anti_aliasing", "smaa"}}) ==
              "resolution=720p;resolution_scale=1;fh1_output_width=1280;fh1_output_height=720;fh1_upscaler=smaa;"
              "swap_post_effect=none;fh1_scene_720p_native_hud=true;fh1_native_scene_scale=1;",
          "SMAA at 1280 x 720");
    Check(flags({{"output", "1080p"}, {"upscaler", "off"}, {"anti_aliasing", "fsr3_native"}}) ==
              "resolution=1080p;resolution_scale=2;fh1_output_width=1920;fh1_output_height=1080;"
              "fh1_upscaler=fsr3_native;swap_post_effect=none;present_effect=fsr;",
          "FSR Native AA as the launcher starts it");
    Check(flags({{"output", "720p"}, {"upscaler", "off"}, {"anti_aliasing", "fsr3_native"}}) ==
              "resolution=720p;resolution_scale=1;",
          "FSR Native AA at 1280 x 720 starts with the game's own anti-aliasing (#1180)");
    RenderStart windows;
    windows.windows = windows.dlss_runtime = true;
    Check(flags({{"output", "1440p"}, {"upscaler", "quality"}, {"anti_aliasing", "integrated"}}, windows) ==
              "resolution=1440p;resolution_scale=2;fh1_output_width=2560;fh1_output_height=1440;"
              "fh1_upscaler=quality;swap_post_effect=none;",
          "DLSS with NVIDIA's runtime, as the launcher starts it");
    Check(flags({{"output", "4k"}, {"upscaler", "off"}, {"anti_aliasing", "dlaa"}}, windows) ==
              "resolution=4k;resolution_scale=3;fh1_output_width=3840;fh1_output_height=2160;fh1_upscaler=dlaa;"
              "swap_post_effect=none;",
          "DLAA with NVIDIA's runtime");
    // Off: the start's upscaler (forza.toml's DLSS, FSR 3's present effect) goes off as in the launcher.
    RenderStart dlss_start;
    dlss_start.upscaler = "quality";
    dlss_start.present_effect = "fsr3";
    Check(flags({{"output", "1080p"}, {"upscaler", "off"}, {"anti_aliasing", "game"}}, dlss_start) ==
              "resolution=1080p;resolution_scale=1;fh1_upscaler=off;present_effect=bilinear;",
          "a saved Off turns the start's upscaler off");
    // Starts that keep forza.toml's values for all four, with a reason.
    const std::vector<Row> smaa = {{"output", "1440p"}, {"upscaler", "off"}, {"anti_aliasing", "smaa"}};
    const std::vector<Row> dlss = {{"output", "1440p"}, {"upscaler", "quality"}, {"anti_aliasing", "integrated"}};
    RenderStart d3d12, regpu, vr, ultrawide, forced, no_runtime;
    d3d12.backend = "d3d12";
    regpu.regpu = true;
    vr.vr = true;
    ultrawide.ultrawide = true;
    forced.set_for_start = {"resolution_scale"};
    no_runtime.windows = true;
    Check(keeps(smaa, d3d12) && keeps(dlss, d3d12), "a separate mode needs Vulkan");
    Check(flags({{"output", "1440p"}, {"resolution_scale", "2"}}, d3d12) == "resolution=1440p;resolution_scale=2;",
          "Direct3D 12 takes Output and MSAA scene resolution");
    Check(keeps(dlss) && keeps(dlss, no_runtime), "DLSS needs Windows and NVIDIA's runtime");
    const std::vector<Row> output_only = {{"output", "1440p"}};
    Check(keeps(smaa, regpu) && keeps(output_only, regpu), "ReGPU reads its own");
    Check(keeps(smaa, vr) && keeps(smaa, ultrawide), "VR and Ultrawide gameplay set them themselves");
    Check(flags(smaa, forced) == "keep: set for this start (resolution_scale)",
          "one of the settings set on the command line keeps all four");
    const std::vector<Row> fsr3_720p = {{"output", "720p"}, {"upscaler", "fsr3_quality"}, {"anti_aliasing", "integrated"}};
    Check(keeps(fsr3_720p), "FSR 3 needs an output of 1080p or more");
    const std::vector<Row> lone_upscaler = {{"upscaler", "fsr3_quality"}}, lone_aa = {{"anti_aliasing", "smaa"}};
    Check(keeps(lone_upscaler) && keeps(lone_aa), "Upscaling without Anti-aliasing (a hand edit) is not taken");
    const std::vector<Row> bad_pair = {{"output", "1080p"}, {"upscaler", "fsr3_quality"}, {"anti_aliasing", "smaa"}},
                           bad_off = {{"output", "1080p"}, {"upscaler", "off"}, {"anti_aliasing", "integrated"}},
                           output_1080p = {{"output", "1080p"}};
    Check(keeps(bad_pair) && keeps(bad_off), "a pair the screen never saves is not taken");
    Check(keeps(output_1080p, dlss_start), "Output alone with the start's upscaling waits for the launcher");
    Check(flags({}).empty(), "nothing saved: nothing to do");
    RenderStart prebuild;
    prebuild.prebuild = true;
    Check(flags(smaa, prebuild) == "keep: a shader prebuild builds the launcher's settings" &&
              keeps(output_only, prebuild),
          "the launcher's shader prebuild run takes none of the four");
    // ReGPU's FSR 1, which the launcher keeps in the file: one reason, not a refused value or a lone row.
    const std::vector<Row> fsr1 = {{"output", "1440p"}, {"upscaler", "fsr1_quality"}, {"anti_aliasing", "integrated"}};
    Check(flags(fsr1) == "keep: FSR 1 is ReGPU's upscaler", "FSR 1 on Vulkan: ReGPU's, kept");
    Check(flags(fsr1, regpu) == "keep: ReGPU reads its Output, Upscaling and MSAA scene resolution itself",
          "FSR 1 on ReGPU: read by ReGPU");
    Check(ReadStartChoices("{\"version\":1,\"settings\":{\"upscaler\":\"fsr1_quality\",\"anti_aliasing\":"
                           "\"integrated\"}}").refused.empty(),
          "FSR 1 rows are not refused values");
    // Output alone: Game MSAA, and the log says why (a launcher-only method is not in the file).
    Check(!RenderStartFlags(output_1080p, RenderStart{}).note.empty() &&
              RenderStartFlags(smaa, RenderStart{}).note.empty(),
          "Output without the Upscaling and Anti-aliasing rows says the start has Game MSAA");
    // After a launcher Play with FSR 3 forza.toml has present_effect = "fsr3": every other mode turns it to
    // bilinear, as the launcher does (ingame.py), or FSR 3's temporal path would stay on.
    RenderStart fsr3_toml;
    fsr3_toml.present_effect = "fsr3";
    RenderStart fsr3_toml_windows = fsr3_toml;
    fsr3_toml_windows.windows = fsr3_toml_windows.dlss_runtime = true;
    const std::vector<Row> dlaa = {{"output", "1440p"}, {"upscaler", "off"}, {"anti_aliasing", "dlaa"}};
    for (const auto& [saved, start, mode] : std::vector<std::tuple<std::vector<Row>, RenderStart, std::string>>{
             {smaa, fsr3_toml, "smaa"}, {dlaa, fsr3_toml_windows, "dlaa"}, {dlss, fsr3_toml_windows, "quality"}}) {
      const auto text = flags(saved, start);
      Check(text.find("fh1_upscaler=" + mode + ";") != std::string::npos &&
                text.find("present_effect=bilinear;") != std::string::npos,
            "a separate method or DLSS after FSR 3 in forza.toml turns FSR 3's present effect off");
    }
    Check(flags({{"output", "1440p"}, {"upscaler", "fsr3_balanced"}, {"anti_aliasing", "integrated"}}, fsr3_toml)
              .find("present_effect=fsr;") != std::string::npos,
          "FSR 3 keeps its present effect");
    // Every mode at every output from one table of sizes (fsr3.SIZES, dlss.output_settings,
    // antialiasing.configure_runtime), so a wrong size or factor fails.
    struct Out { const char *name, *width, *height, *scale; };
    const Out outputs[] = {{"720p", "1280", "720", "1"}, {"1080p", "1920", "1080", "2"},
                           {"1440p", "2560", "1440", "2"}, {"4k", "3840", "2160", "3"}};
    for (const auto& o : outputs) {
      const std::string sized = std::string("resolution=") + o.name + ";resolution_scale=" + o.scale +
                                ";fh1_output_width=" + o.width + ";fh1_output_height=" + o.height + ";";
      const bool small = std::string(o.name) == "720p";
      for (const char* fsr3 : {"fsr3_quality", "fsr3_balanced", "fsr3_performance"}) {
        const auto text = flags({{"output", o.name}, {"upscaler", fsr3}, {"anti_aliasing", "integrated"}});
        Check(small ? text.rfind("keep: ", 0) == 0
                    : text == sized + "fh1_upscaler=" + fsr3 + ";swap_post_effect=none;present_effect=fsr;",
              "FSR 3 at every output and mode");
      }
      for (const char* nvidia : {"quality", "balanced", "dlss"}) {
        const auto text = flags({{"output", o.name}, {"upscaler", nvidia}, {"anti_aliasing", "integrated"}}, windows);
        Check(small ? text.rfind("keep: ", 0) == 0 : text == sized + "fh1_upscaler=" + nvidia + ";swap_post_effect=none;",
              "DLSS at every output and mode");
      }
      const auto dlaa_text = flags({{"output", o.name}, {"upscaler", "off"}, {"anti_aliasing", "dlaa"}}, windows);
      Check(small ? dlaa_text.rfind("keep: ", 0) == 0 : dlaa_text == sized + "fh1_upscaler=dlaa;swap_post_effect=none;",
            "DLAA at every output");
      const auto native = flags({{"output", o.name}, {"upscaler", "off"}, {"anti_aliasing", "fsr3_native"}});
      Check(native == (small ? std::string("resolution=720p;resolution_scale=1;")
                             : sized + "fh1_upscaler=fsr3_native;swap_post_effect=none;present_effect=fsr;"),
            "FSR Native AA at every output (the game's own at 720p)");
      Check(flags({{"output", o.name}, {"upscaler", "off"}, {"anti_aliasing", "smaa"}}) ==
                sized + "fh1_upscaler=smaa;swap_post_effect=none;fh1_scene_720p_native_hud=true;"
                        "fh1_native_scene_scale=" + o.scale + ";",
            "SMAA at every output");
      Check(flags({{"output", o.name}, {"upscaler", "off"}, {"anti_aliasing", "game"}, {"resolution_scale", "3"}}) ==
                std::string("resolution=") + o.name + ";resolution_scale=3;",
            "Off with Game MSAA keeps the saved scene scale at every output");
    }
    Check(flags({{"resolution_scale", "3"}}) == "resolution=720p;resolution_scale=3;",
          "MSAA scene resolution alone, at the start's output (Default is 1280 x 720)");
  }

  if (failures) return EXIT_FAILURE;
  std::fputs("graphics menu save: changed rows, merge, damaged files, start choices passed\n", stderr);
  return EXIT_SUCCESS;
}
