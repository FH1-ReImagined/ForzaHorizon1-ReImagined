// Build with the patched MoltenVK GPUObjects directory on the include path.
#include "FH1ScheduledQueue.h"

#include <cstdlib>
#include <initializer_list>
#include <iostream>

static uint64_t issue(FH1ScheduledQueue& queue, uint64_t timeUs, bool expectShort) {
    bool shorten = false;
    auto request = queue.schedule(timeUs, shorten);
    if (shorten != expectShort) {
        std::cerr << "Unexpected presentation duration at " << timeUs << " us\n";
        std::exit(1);
    }
    return request.id;
}

int main() {
    FH1ScheduledQueue queue;
    auto first = issue(queue, 1000, false);
    auto second = issue(queue, 17000, false);
    issue(queue, 33000, false);
    queue.retire(first);
    auto fourth = issue(queue, 49000, true);
    queue.retire(second);
    issue(queue, 65000, false);
    queue.retire(fourth);

    // Requests left over from a pause have expired. The late second callback
    // arrives after its slot has been reused and must leave the new ticket intact.
    auto afterPause = issue(queue, 315000, false);
    issue(queue, 331000, false);
    queue.retire(second);
    issue(queue, 347000, false);
    queue.retire(afterPause);
    issue(queue, 363000, true);

    FH1ScheduledQueue drained;
    for (unsigned i = 0; i < 12; ++i) {
        auto ticket = issue(drained, 1000 + i * 16000, false);
        drained.retire(ticket);
    }

    FH1ScheduledQueue stalled;
    issue(stalled, 1, false);
    issue(stalled, 10001, false);
    issue(stalled, 20001, false);
    issue(stalled, 80001, false);

    FH1ScheduledQueue resumed;
    auto a = issue(resumed, 100, false);
    auto b = issue(resumed, 16100, false);
    auto c = issue(resumed, 32100, false);
    resumed.retire(a);
    resumed.retire(b);
    issue(resumed, 48100, false); // only one older request
    issue(resumed, 64100, false); // first deep request after the drain
    resumed.retire(c);
    issue(resumed, 80100, true);

    // A dropped drawable also retires its ticket, but cannot confirm that
    // the previous correction made it to the display.
    for (bool presented : {false, true}) {
        FH1ScheduledQueue loaded;
        uint64_t tickets[13]{};
        for (unsigned i = 0; i < 13; ++i) {
            if (i >= 3) loaded.retire(tickets[i - 3], presented);
            bool expectShort = i == 3 || (presented && i == 10);
            tickets[i] = issue(loaded, 1000 + i * 16000, expectShort);
        }
    }
}
