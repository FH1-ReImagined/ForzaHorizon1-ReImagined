#pragma once
#include <mutex>
#include <string>
#include <vector>
// The format string of every line logged, for stall_watch_test.cpp.
inline std::mutex stall_test_log_mutex;
inline std::vector<std::string> stall_test_log_lines;
template <typename... T> void StallTestLog(const char* format, const T&...) {
  std::lock_guard lock(stall_test_log_mutex);
  stall_test_log_lines.push_back(format);
}
#define REXLOG_WARN(...) StallTestLog(__VA_ARGS__)
#define REXLOG_INFO(...) StallTestLog(__VA_ARGS__)
