// rc_sched.cpp — guest thread scheduler implementation.
#include "rc_sched.h"

#include <atomic>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <memory>
#include <mutex>
#include <thread>
#include <unordered_map>
#include <vector>

namespace rc {
namespace {

constexpr uint32_t kThreadStackSize = 0x40000u;  // 256 KiB per guest thread

struct Thread {
    uint32_t uid = 0;
    uint32_t entry = 0;
    uint32_t arg = 0;
    uint32_t priority = 0;
    uint32_t stack_top = 0;
    Cpu cpu{};
    std::thread host;
    std::atomic<bool> finished{false};
    uint32_t exit_status = 0;
};

struct GuestMutex {
    uint32_t owner = 0;
    int recursion = 0;
    std::mutex m;
    std::condition_variable cv;
};

struct GuestSema {
    int count = 0;
    int max = 0;
    std::mutex m;
    std::condition_variable cv;
};

struct GuestEventFlag {
    uint32_t bits = 0;
    std::mutex m;
    std::condition_variable cv;
};

struct Sched {
    uint8_t* mem = nullptr;
    uint32_t mem_size = 0;
    std::mutex mu;
    std::unordered_map<uint32_t, std::unique_ptr<Thread>> threads;
    std::unordered_map<uint32_t, std::unique_ptr<GuestMutex>> mutexes;
    std::unordered_map<uint32_t, std::unique_ptr<GuestSema>> semas;
    std::unordered_map<uint32_t, std::unique_ptr<GuestEventFlag>> eventflags;
    uint32_t next_uid = 0x100u;
    uint32_t stack_cursor = 0;
};

Sched* g_sched = nullptr;
thread_local Thread* t_thread = nullptr;

uint32_t next_uid(Sched& s) { return s.next_uid++; }

void thread_runner(Thread* t) {
    t_thread = t;
    Cpu& c = t->cpu;
    c.mem = g_sched->mem;
    c.mem_size = g_sched->mem_size;
    std::memset(c.r, 0, sizeof(c.r));
    std::memset(c.d, 0, sizeof(c.d));
    c.fpscr = 0;
    c.cpsr = kFlagT;
    c.r[13] = t->stack_top;
    c.r[0] = t->arg;
    c.r[14] = 0;
    c.next_pc = t->entry & ~1u;
    c.current_pc = c.next_pc;
    c.thumb = t->entry & 1u;
    c.running = true;
    c.faulted = false;
    c.blocks_run = 0;
    c.max_blocks = 0;
    while (c.running) {
        if (!c.step_block()) break;
    }
    t->finished = true;
    if (std::getenv("RC_SCHED_TRACE")) std::fprintf(stderr, "[sched] thread %u finished\n", t->uid);
}

Thread* find_thread(uint32_t uid) {
    auto it = g_sched->threads.find(uid);
    return it == g_sched->threads.end() ? nullptr : it->second.get();
}

} // namespace

void rc_sched_boot(uint8_t* mem, uint32_t mem_size) {
    if (g_sched) rc_sched_shutdown();
    g_sched = new Sched();
    g_sched->mem = mem;
    g_sched->mem_size = mem_size;
    g_sched->stack_cursor = kStackTop;
}

void rc_sched_shutdown() {
    if (!g_sched) return;
    {
        std::lock_guard<std::mutex> lk(g_sched->mu);
        for (auto& kv : g_sched->threads) {
            if (kv.second->host.joinable()) kv.second->host.join();
        }
    }
    delete g_sched;
    g_sched = nullptr;
}

void rc_sched_run_main(uint32_t entry, uint32_t arg) {
    Thread main_thread;
    // Non-zero: 0 is the "mutex is free" sentinel, so the main thread must not
    // share that value or a mutex looks unlocked while main holds it.
    main_thread.uid = 0xFFFF0001u;
    main_thread.entry = entry;
    main_thread.arg = arg;
    main_thread.stack_top = kStackTop;
    t_thread = &main_thread;
    Cpu& c = main_thread.cpu;
    c.mem = g_sched->mem;
    c.mem_size = g_sched->mem_size;
    std::memset(c.r, 0, sizeof(c.r));
    std::memset(c.d, 0, sizeof(c.d));
    c.fpscr = 0;
    c.cpsr = kFlagT;
    c.r[13] = kStackTop;
    c.r[0] = arg;
    c.r[14] = 0;
    c.next_pc = entry & ~1u;
    c.current_pc = c.next_pc;
    c.thumb = entry & 1u;
    c.running = true;
    c.faulted = false;
    while (c.running) {
        if (!c.step_block()) break;
    }
    main_thread.finished = true;
}

void rc_sched_join_all() {
    if (!g_sched) return;
    for (;;) {
        std::vector<std::thread> pending;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            bool any = false;
            for (auto& kv : g_sched->threads) {
                if (!kv.second->finished.load()) { any = true; break; }
            }
            if (!any) break;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
    }
    std::lock_guard<std::mutex> lk(g_sched->mu);
    for (auto& kv : g_sched->threads) {
        if (kv.second->host.joinable()) kv.second->host.join();
    }
}

int rc_sched_hle(Cpu& c, uint32_t r0, uint32_t r1, uint32_t r2, uint32_t r3) {
    if (!g_sched) return -1;
    const uint32_t nid = c.r[12];
    static const bool trace = std::getenv("RC_SCHED_TRACE") != nullptr;
    if (trace) {
        std::fprintf(stderr, "[sched] tid=%u nid=0x%08x r0=0x%x r1=0x%x r2=0x%x r3=0x%x\n",
                     t_thread ? t_thread->uid : 0u, nid, r0, r1, r2, r3);
    }
    switch (nid) {
    case kNidCreateThread: {
        // r0 = name ptr, r1 = entry, r2 = priority, r3 = stack size
        auto t = std::make_unique<Thread>();
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            t->uid = next_uid(*g_sched);
            uint32_t stack = r3 ? (r3 + 0xFFFu) & ~0xFFFu : kThreadStackSize;
            g_sched->stack_cursor -= stack + 0x1000u;
            t->stack_top = g_sched->stack_cursor;
            t->entry = r1;
            t->priority = r2;
            uint32_t uid = t->uid;
            g_sched->threads[uid] = std::move(t);
            return static_cast<int>(uid);
        }
    }
    case kNidStartThread: {
        Thread* t;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            t = find_thread(r0);
            if (!t) return -1;
            t->arg = r1;
            t->host = std::thread(thread_runner, t);
        }
        return 0;
    }
    case kNidExitThread:
    case kNidExitDeleteThread: {
        if (t_thread) {
            t_thread->exit_status = r0;
            t_thread->finished = true;
        }
        c.running = false;
        c.next_pc = 0;
        return 0;
    }
    case kNidDeleteThread: {
        std::lock_guard<std::mutex> lk(g_sched->mu);
        auto it = g_sched->threads.find(r0);
        if (it != g_sched->threads.end()) {
            if (it->second->host.joinable()) it->second->host.join();
            g_sched->threads.erase(it);
        }
        return 0;
    }
    case kNidDelayThread:
        std::this_thread::sleep_for(std::chrono::microseconds(r0));
        return 0;
    case kNidCreateMutex:
    case kNidTestCreateMutex: {
        std::lock_guard<std::mutex> lk(g_sched->mu);
        uint32_t uid = next_uid(*g_sched);
        g_sched->mutexes[uid] = std::make_unique<GuestMutex>();
        return static_cast<int>(uid);
    }
    case kNidLockMutex:
    case kNidTestLockMutex: {
        GuestMutex* m;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            auto it = g_sched->mutexes.find(r0);
            if (it == g_sched->mutexes.end()) return -1;
            m = it->second.get();
        }
        uint32_t self = t_thread ? t_thread->uid : 0;
        std::unique_lock<std::mutex> lk(m->m);
        m->cv.wait(lk, [&] { return m->owner == 0 || m->owner == self; });
        m->owner = self;
        ++m->recursion;
        return 0;
    }
    case kNidUnlockMutex:
    case kNidTestUnlockMutex: {
        GuestMutex* m;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            auto it = g_sched->mutexes.find(r0);
            if (it == g_sched->mutexes.end()) return -1;
            m = it->second.get();
        }
        std::lock_guard<std::mutex> lk(m->m);
        if (m->recursion > 0 && --m->recursion == 0) m->owner = 0;
        m->cv.notify_all();
        return 0;
    }
    case kNidCreateSema:
    case kNidTestCreateSema: {
        std::lock_guard<std::mutex> lk(g_sched->mu);
        uint32_t uid = next_uid(*g_sched);
        auto s = std::make_unique<GuestSema>();
        s->count = static_cast<int>(r0);
        s->max = static_cast<int>(r1);
        g_sched->semas[uid] = std::move(s);
        return static_cast<int>(uid);
    }
    case kNidWaitSema:
    case kNidTestWaitSema: {
        GuestSema* s;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            auto it = g_sched->semas.find(r0);
            if (it == g_sched->semas.end()) return -1;
            s = it->second.get();
        }
        std::unique_lock<std::mutex> lk(s->m);
        s->cv.wait(lk, [&] { return s->count > 0; });
        --s->count;
        return 0;
    }
    case kNidSignalSema:
    case kNidTestSignalSema: {
        GuestSema* s;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            auto it = g_sched->semas.find(r0);
            if (it == g_sched->semas.end()) return -1;
            s = it->second.get();
        }
        std::lock_guard<std::mutex> lk(s->m);
        if (s->count < s->max) ++s->count;
        s->cv.notify_all();
        return 0;
    }
    case kNidDeleteSema: {
        std::lock_guard<std::mutex> lk(g_sched->mu);
        g_sched->semas.erase(r0);
        return 0;
    }
    case kNidCreateEventFlag: {
        std::lock_guard<std::mutex> lk(g_sched->mu);
        uint32_t uid = next_uid(*g_sched);
        auto e = std::make_unique<GuestEventFlag>();
        e->bits = r0;
        g_sched->eventflags[uid] = std::move(e);
        return static_cast<int>(uid);
    }
    case kNidWaitEventFlag: {
        GuestEventFlag* e;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            auto it = g_sched->eventflags.find(r0);
            if (it == g_sched->eventflags.end()) return -1;
            e = it->second.get();
        }
        const uint32_t want = r1;
        const bool wait_all = (r2 & 1u) != 0;
        std::unique_lock<std::mutex> lk(e->m);
        e->cv.wait(lk, [&] {
            return wait_all ? (e->bits & want) == want : (e->bits & want) != 0;
        });
        if (wait_all) e->bits &= ~want;
        else e->bits &= ~(want & e->bits);
        return 0;
    }
    case kNidSetEventFlag: {
        GuestEventFlag* e;
        {
            std::lock_guard<std::mutex> lk(g_sched->mu);
            auto it = g_sched->eventflags.find(r0);
            if (it == g_sched->eventflags.end()) return -1;
            e = it->second.get();
        }
        std::lock_guard<std::mutex> lk(e->m);
        e->bits |= r1;
        e->cv.notify_all();
        return 0;
    }
    case kNidSignalCond:
    case kNidDeleteCond:
    case kNidChangePriority:
    case kNidGetSemaInfo:
        return 0;
    case kNidGetThreadId:
        return t_thread ? static_cast<int>(t_thread->uid) : 0;
    default:
        std::fprintf(stderr, "rc_sched: unhandled NID 0x%08x\n", nid);
        return -1;
    }
}

} // namespace rc
