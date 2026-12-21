// What a Save of the Graphics screen stores (#1092): only the changed rows, merged into the file an
// earlier Save left. Standalone: g++ -std=c++17 graphics_menu_save_test.cpp
#include "../src/platform/graphics_menu_save.h"

#include <cstdio>
#include <cstdlib>
#include <string>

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

  if (failures) return EXIT_FAILURE;
  std::fputs("graphics menu save: changed rows, merge, damaged files passed\n", stderr);
  return EXIT_SUCCESS;
}
