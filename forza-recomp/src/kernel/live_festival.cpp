#include "live_festival.h"

#include "../platform/socket.h"
#include "identity.h"
#include "live.h"
#include "live_auth.h"

#include <rapidjson/document.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <charconv>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <deque>
#include <mutex>
#include <string_view>
#include <stdexcept>
#include <system_error>
#include <unordered_set>
#include <thread>

namespace forza::live_festival {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
using Result = std::shared_ptr<const Snapshot>;

Result Notice(Status status, std::string text) {
  auto result = std::make_shared<Snapshot>();
  result->status = status;
  result->message = std::move(text);
  return result;
}

bool ValidId(std::string_view id) {
  return !id.empty() && id.size() <= 96 && std::all_of(id.begin(), id.end(), [](char c) {
    return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-';
  });
}

const rapidjson::Value& Field(const rapidjson::Value& object, const char* name) {
  thread_local const rapidjson::Value missing;
  if (!object.IsObject()) return missing;
  auto it = object.FindMember(name);
  return it == object.MemberEnd() ? missing : it->value;
}

std::string Label(const rapidjson::Value& object, const char* name) {
  const auto& value = Field(object, name);
  if (!value.IsString() || value.GetStringLength() > 512) return {};
  std::string text(value.GetString(), value.GetStringLength());
  for (char& c : text)
    if (static_cast<unsigned char>(c) < 32 || c == 127) c = ' ';
  return text;
}

int Count(const rapidjson::Value& object, const char* name) {
  const auto& value = Field(object, name);
  return value.IsInt() ? value.GetInt() : -1;
}

Result Decode(View view, std::string_view id, std::string_view body, std::chrono::seconds& ttl) {
  auto invalid = [] { return Notice(Status::Error, "The server returned unreadable festival data."); };
  rapidjson::Document doc;
  if (body.find('\0') != body.npos ||
      doc.Parse<rapidjson::kParseValidateEncodingFlag | rapidjson::kParseIterativeFlag>(
          body.data(), body.size()).HasParseError()) return invalid();
  auto result = std::make_shared<Snapshot>();
  result->status = Status::Ready;
  if (view == View::Boards) {
    const auto& boards = Field(doc, "boards");
    if (!boards.IsArray() || boards.Size() > 4096) return invalid();
    std::unordered_set<std::string> ids;
    for (const auto& row : boards.GetArray()) {
      Board board{Label(row, "id"), Label(row, "name"), Label(row, "typeName"), Count(row, "players")};
      if (!ValidId(board.id) || !ids.insert(board.id).second || board.name.empty() || board.players < 0) return invalid();
      result->boards.push_back(std::move(board));
    }
  } else if (view == View::Standings) {
    const auto& rows = Field(doc, "rows");
    if (Label(doc, "id") != id || !rows.IsArray() || rows.Size() > 100) return invalid();
    for (const auto& row : rows.GetArray()) {
      Standing standing{Count(row, "rank"), Label(row, "gamertag"), Label(row, "display"),
                        Label(row, "car"), Label(row, "class")};
      if (standing.rank < 1 || standing.gamertag.empty() || standing.display.empty()) return invalid();
      result->standings.push_back(std::move(standing));
    }
  } else {
    const auto& gift = Field(doc, "gift");
    const auto& personal = Field(Field(doc, "player"), "gift");
    if (Count(gift, "credits") > 0 && Count(gift, "after") > 0 && Count(personal, "finished") >= 0) {
      result->gift_credits = Count(gift, "credits");
      result->gift_target = Count(gift, "after");
      result->gift_finished = Count(personal, "finished");
      result->gift_sent = Field(personal, "sent").IsInt64() && Field(personal, "sent").GetInt64() > 0;
    }
    const auto& sets = Field(doc, "sets");
    if (!sets.IsArray() || sets.Size() > 16 || !Field(doc, "player").IsObject()) return invalid();
    const auto& now = Field(doc, "now");
    std::unordered_set<std::string> objective_ids;
    for (const auto& set : sets.GetArray()) {
      const auto kind = Label(set, "kind");
      const auto& ends = Field(set, "ends");
      const auto& objectives = Field(set, "objectives");
      if ((kind != "daily" && kind != "weekly") || !ends.IsInt64() || ends.GetInt64() <= 0 ||
          !objectives.IsArray() || objectives.Size() > 100) return invalid();
      if (now.IsInt64() && now.GetInt64() >= 0 && ends.GetInt64() > now.GetInt64())
        ttl = (std::min)(ttl, std::chrono::seconds(ends.GetInt64() - now.GetInt64()));
      for (const auto& row : objectives.GetArray()) {
        Objective obj{kind, Label(row, "title"), Count(row, "progress"), Count(row, "target"), ends.GetInt64(), Label(row, "type"), Label(row, "id")};
        if (obj.title.empty() || obj.target < 1 || obj.progress < 0 || obj.progress > obj.target) return invalid();
        // Old servers can omit IDs. The UI uses the row index in that case;
        // validate the effective ID across the full rotation before publishing it.
        if (!objective_ids.insert(obj.id.empty() ? std::to_string(result->objectives.size()) : obj.id).second)
          return invalid();
        result->objectives.push_back(std::move(obj));
      }
    }
  }
  return result;
}

struct Endpoint {
  uint32_t ip = 0;
  uint16_t port = 0;
  uint64_t xuid = 0;
  bool operator==(const Endpoint&) const = default;
};

struct Job {
  View view;
  std::string id;
  Endpoint endpoint;
  uint64_t generation, serial;
};

struct Socket {
  sock::Handle fd;
  ~Socket() { if (fd != sock::kInvalid) sock::Close(fd); }
};

Result Unavailable() {
  return Notice(Status::Error, "The Forza Live server did not respond.");
}

Result DecodeResponse(const Job& job, std::string_view response, std::chrono::seconds& ttl) {
  auto head = response.find("\r\n\r\n");
  if (head == response.npos || head > 16384 || response.size() < 13 ||
      (!response.starts_with("HTTP/1.0 ") && !response.starts_with("HTTP/1.1 ")) ||
      (response[12] != ' ' && response.substr(12, 2) != "\r\n")) return Unavailable();
  const auto status = response.substr(9, 3);
  if (status == "403") return Notice(Status::Error, "The server could not verify your Forza Live identity.");
  if (status == "404") return Notice(Status::Error, "This content is unavailable on this server.");
  if (status == "429") return Notice(Status::Error, "The server is busy. Try again shortly.");
  if (status != "200") return Unavailable();
  auto body = response.substr(head + 4);
  // Forza Live responds with a Content-Length and closes this connection.
  // Check the length so a partial response cannot be accepted as a full document.
  std::string headers(response.substr(0, head));
  for (char& c : headers) if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
  const auto pos = headers.find("\r\ncontent-length:");
  if (pos != headers.npos) {
    if (headers.find("\r\ncontent-length:", pos + 1) != headers.npos) return Unavailable();
    const char* start = headers.data() + pos + sizeof("\r\ncontent-length:") - 1;
    const char* end = headers.data() + headers.size();
    while (start < end && (*start == ' ' || *start == '\t')) ++start;
    size_t size = 0;
    auto parsed = std::from_chars(start, end, size);
    if (parsed.ec != std::errc() || (parsed.ptr < end && *parsed.ptr != '\r') || size != body.size())
      return Unavailable();
  }
  return Decode(job.view, job.id, body, ttl);
}

Result Fetch(const Job& job, const std::atomic<uint64_t>& generation,
             const std::atomic<uint64_t>& wanted, std::chrono::seconds& ttl) {
  auto current = [&] { return generation.load() == job.generation && wanted.load() == job.serial; };
  const auto deadline = Clock::now() + 6s;
  sock::Startup();
  Socket socket{::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)};
  if (socket.fd == sock::kInvalid || !sock::SetNonblocking(socket.fd, true)) return Unavailable();
  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_addr.s_addr = htonl(job.endpoint.ip);
  addr.sin_port = htons(job.endpoint.port);
  auto wait = [&](short events) {
    sock::PollFd descriptor{socket.fd, events, 0};
    while (current() && Clock::now() < deadline) {
      const int rc = sock::Poll(&descriptor, 1, 100);
      if (rc != 0) return rc > 0;
    }
    return false;
  };
  if (::connect(socket.fd, reinterpret_cast<const sockaddr*>(&addr), sizeof(addr)) != 0) {
    if (sock::LastError() != sock::kEWouldBlock || !wait(POLLOUT)) return Unavailable();
    int error = 0;
#ifdef _WIN32
    int len = sizeof(error);
#else
    socklen_t len = sizeof(error);
#endif
    if (getsockopt(socket.fd, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&error), &len) || error)
      return Unavailable();
  }
  char host[INET_ADDRSTRLEN]{};
  if (!inet_ntop(AF_INET, &addr.sin_addr, host, sizeof(host))) return Unavailable();
  std::string path = "/leaderboards";
  if (job.view == View::Standings) path += "/" + job.id + "?limit=100";
  if (job.view == View::Playlist) path = "/challenges/progress";
  std::string request = "GET " + path + " HTTP/1.0\r\nHost: " + host + ":" +
                        std::to_string(job.endpoint.port) + "\r\nConnection: close\r\nAccept: application/json\r\n";
  if (!current()) return Unavailable();
  if (job.view == View::Playlist) request += live_auth::RequestLines(request, {});
  request += "\r\n";
  for (size_t sent = 0; sent < request.size();) {
    if (!wait(POLLOUT)) return Unavailable();
    const auto n = sock::Send(socket.fd, request.data() + sent, request.size() - sent);
    if (n < 0 && sock::LastError() == sock::kEWouldBlock) continue;
    if (n <= 0) return Unavailable();
    sent += static_cast<size_t>(n);
  }
  std::array<char, 8192> buffer;
  std::string response;
  while (wait(POLLIN)) {
    const auto n = sock::Recv(socket.fd, buffer.data(), buffer.size());
    if (n < 0 && sock::LastError() == sock::kEWouldBlock) continue;
    if (n < 0) return Unavailable();
    if (!n) {
      return DecodeResponse(job, response, ttl);
    }
    response.append(buffer.data(), static_cast<size_t>(n));
    if (response.size() > 2 * 1024 * 1024) return Unavailable();
  }
  return Unavailable();
}

struct Entry {
  std::string id;
  uint64_t serial = 0;
  bool pending = false;
  Result result;
  Clock::time_point expires;
};

struct Client {
  std::mutex mutex;
  std::condition_variable changed;
  std::array<Entry, 3> entries;
  std::array<std::atomic<uint64_t>, 3> wanted{};
  std::deque<Job> queue;
  Endpoint endpoint;
  std::atomic<uint64_t> generation{0};
  uint64_t next = 0;
  bool stop = false;
  std::thread worker;

  ~Client() {
    {
      std::lock_guard lock(mutex);
      stop = true;
      ++generation;
    }
    changed.notify_one();
    if (worker.joinable()) worker.join();
  }

  void Clear() {  // mutex held
    ++generation;
    queue.clear();
    entries = {};
    endpoint = {};
  }

  void Run() {
    std::unique_lock lock(mutex);
    for (;;) {
      changed.wait(lock, [&] { return stop || !queue.empty(); });
      if (stop) return;
      Job job = std::move(queue.front());
      queue.pop_front();
      lock.unlock();
      auto ttl = 60s;
      Result result;
      try {
        result = Fetch(job, generation, wanted[static_cast<size_t>(job.view)], ttl);
      } catch (const std::runtime_error&) {
        // For example, the host may be unable to supply entropy to the signer.
        result = Unavailable();
      }
      lock.lock();
      auto& entry = entries[static_cast<size_t>(job.view)];
      if (generation != job.generation || entry.serial != job.serial) continue;
      entry.pending = false;
      entry.expires = Clock::now() + (result->status == Status::Ready ? ttl : 15s);
      entry.result = std::move(result);
    }
  }
};

Client& Service() {
  static Client client;
  return client;
}

}  // namespace

void Disconnect() {
  auto& client = Service();
  std::lock_guard lock(client.mutex);
  client.Clear();
}

Result Read(View view, std::string board_id, bool refresh) {
  static const auto offline = Notice(Status::Offline, "Join Forza Live to see festival activity.");
  static const auto disabled = Notice(Status::Offline, "Enable Challenges in the launcher to see your playlist.");
  static const auto unsigned_in = Notice(Status::Offline, "Sign in to Forza Live to see your playlist progress.");
  static const auto invalid_id = Notice(Status::Error, "Choose an available leaderboard.");
  static const auto loading = Notice(Status::Loading, "Loading from Forza Live…");
  const char* pref = std::getenv("FORZA_LIVE_CHALLENGES");
  if (view == View::Playlist && pref && std::string_view(pref) == "0") return disabled;
  if (view == View::Standings && !ValidId(board_id)) return invalid_id;
  auto& client = Service();
  std::lock_guard lock(client.mutex);
  Endpoint endpoint;
  if (!LiveMenuServerHttp(endpoint.ip, endpoint.port)) {
    if (client.endpoint.port) client.Clear();
    return offline;
  }
  endpoint.xuid = IdentityXuid();
  if (client.endpoint != endpoint) {
    client.Clear();
    client.endpoint = endpoint;
  }
  const auto slot = static_cast<size_t>(view);
  auto& entry = client.entries[slot];
  if (view == View::Playlist && (!endpoint.xuid || !LiveSignin() || !live_auth::Ready())) {
    if (entry.result) {
      client.wanted[slot] = 0;
      std::erase_if(client.queue, [view](const Job& job) { return job.view == view; });
      entry = {};
    }
    return unsigned_in;
  }
  if (entry.id != board_id) {
    entry = {};
    entry.id = board_id;
  }
  if (!entry.pending && (refresh || !entry.result || Clock::now() >= entry.expires)) {
    if (!client.worker.joinable()) {
      try {
        client.worker = std::thread([&client] { client.Run(); });
      } catch (const std::system_error&) {
        entry.result = Unavailable();
        entry.expires = Clock::now() + 15s;
        return entry.result;
      }
    }
    std::erase_if(client.queue, [view](const Job& job) { return job.view == view; });
    entry.pending = true;
    if (!entry.result || refresh) entry.result = loading;
    entry.serial = ++client.next;
    client.wanted[slot] = entry.serial;
    client.queue.push_back({view, std::move(board_id), endpoint, client.generation.load(), entry.serial});
    client.changed.notify_one();
  }
  return entry.result;
}

}  // namespace forza::live_festival
