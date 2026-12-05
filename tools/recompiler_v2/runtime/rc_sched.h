// rc_sched.h — cooperative guest thread scheduler for the static-recompiled
// Uncharted port. One host std::thread per guest thread, each with its own
// Cpu register file over the shared guest memory window.
//
// This is not an emulator: guest code still runs as natively compiled blocks.
// The scheduler only provides what the original OS kernel provided to the
// game: threads, mutexes, semaphores, event flags and sleeps.
#pragma once

#include "recomp.h"

#include <cstdint>

namespace rc {

// --- SceThreadmgr NIDs actually imported by the game ---------------------
constexpr uint32_t kNidCreateThread      = 0xC5C11EE7u;
constexpr uint32_t kNidStartThread       = 0xF08DE149u;
constexpr uint32_t kNidExitThread        = 0x0C8A38E1u;
constexpr uint32_t kNidExitDeleteThread  = 0x1D17DECFu;
constexpr uint32_t kNidDeleteThread      = 0x1BBDE3D9u;
constexpr uint32_t kNidDelayThread       = 0x4B675D05u;
constexpr uint32_t kNidUnlockMutex       = 0x1A372EC8u;
constexpr uint32_t kNidSignalSema        = 0xE6B761D1u;
constexpr uint32_t kNidDeleteSema        = 0xDB32948Au;
constexpr uint32_t kNidSignalCond        = 0x6ED2E2DCu;
constexpr uint32_t kNidDeleteCond        = 0x879E6EBDu;
constexpr uint32_t kNidChangePriority    = 0xBD0139F2u;
constexpr uint32_t kNidGetSemaInfo       = 0x03E23AF6u;

// Additional SceThreadmgr NIDs whose identity is not yet confirmed in the
// import table (the game imports 15 thread functions; four are unresolved).
// They are handled by number once identified. Values below are the official
// vita-headers NIDs where known.
constexpr uint32_t kNidCreateMutex       = 0x6E0DB5A0u;
constexpr uint32_t kNidLockMutex         = 0x9B423AECu;
constexpr uint32_t kNidCreateSema        = 0xD27060CFu;
constexpr uint32_t kNidWaitSema          = 0x4E3DCA27u;
constexpr uint32_t kNidCreateEventFlag   = 0x69E7E68Au;
constexpr uint32_t kNidWaitEventFlag     = 0x0CF3F540u;
constexpr uint32_t kNidSetEventFlag      = 0x38DE62C0u;
constexpr uint32_t kNidGetThreadId       = 0x383D9CEAu;

// Private NID range used by the scheduler self-tests (never called by the
// game): keeps test coverage independent of NID identification.
constexpr uint32_t kNidTestCreateMutex   = 0xF0000001u;
constexpr uint32_t kNidTestLockMutex     = 0xF0000002u;
constexpr uint32_t kNidTestUnlockMutex   = 0xF0000003u;
constexpr uint32_t kNidTestCreateSema    = 0xF0000004u;
constexpr uint32_t kNidTestWaitSema      = 0xF0000005u;
constexpr uint32_t kNidTestSignalSema    = 0xF0000006u;

// Initialises the scheduler for a guest memory window. The window must stay
// alive until rc_sched_shutdown.
void rc_sched_boot(uint8_t* mem, uint32_t mem_size);
void rc_sched_shutdown();

// Runs the guest entry point on the calling thread as thread 0 and returns
// when it exits. Other guest threads run on their own host threads.
void rc_sched_run_main(uint32_t entry, uint32_t arg);

// HLE entry point for every SceThreadmgr NID (wired by the generated table).
int rc_sched_hle(Cpu& c, uint32_t r0, uint32_t r1, uint32_t r2, uint32_t r3);

// Waits until every guest thread has finished (used by the test harness).
void rc_sched_join_all();

} // namespace rc
