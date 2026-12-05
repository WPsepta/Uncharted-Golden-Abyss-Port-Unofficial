typedef unsigned int u32;
typedef unsigned char u8;
#define OUT ((volatile u32 *)0x81020000u)

static inline int hle(u32 nid, int a, int b, int c, int d) {
    register int r0 asm("r0") = a;
    register int r1 asm("r1") = b;
    register int r2 asm("r2") = c;
    register int r3 asm("r3") = d;
    register int r12 asm("r12") = (int)nid;
    asm volatile("svc 0" : "+r"(r0)
                 : "r"(r1), "r"(r2), "r"(r3), "r"(r12) : "memory");
    return r0;
}
#define NID_CREATE_MUTEX 0xF0000001
#define NID_LOCK_MUTEX   0xF0000002
#define NID_UNLOCK_MUTEX 0xF0000003
#define NID_CREATE_SEMA  0xF0000004
#define NID_WAIT_SEMA    0xF0000005
#define NID_SIGNAL_SEMA  0xF0000006
#define NID_CREATE_THREAD 0xC5C11EE7
#define NID_START_THREAD  0xF08DE149
#define NID_EXIT_THREAD   0x0C8A38E1

static volatile u32 counter, mutex_uid, sema_uid;

static void thread_fn(void) {
    hle(NID_LOCK_MUTEX, (int)mutex_uid, 0, 0, 0);
    counter = counter + 1;
    hle(NID_UNLOCK_MUTEX, (int)mutex_uid, 0, 0, 0);
    hle(NID_SIGNAL_SEMA, (int)sema_uid, 0, 0, 0);
    hle(NID_EXIT_THREAD, 0, 0, 0, 0);
    for (;;) {}
}

u32 compute(u32 seed) {
    (void)seed;
    mutex_uid = (u32)hle(NID_CREATE_MUTEX, 0, 0, 0, 0);
    sema_uid = (u32)hle(NID_CREATE_SEMA, 0, 1, 0, 0);
    hle(NID_LOCK_MUTEX, (int)mutex_uid, 0, 0, 0);
    u32 tid = (u32)hle(NID_CREATE_THREAD, 0, ((u32)&thread_fn) | 1u, 0x10, 0x10000);
    hle(NID_START_THREAD, (int)tid, 0, 0, 0);
    for (u32 i = 0; i < 100000; i++) counter = counter + 1;
    hle(NID_UNLOCK_MUTEX, (int)mutex_uid, 0, 0, 0);
    hle(NID_WAIT_SEMA, (int)sema_uid, 0, 0, 0);
    OUT[1] = counter;
    OUT[2] = tid;
    OUT[0] = 2;
    return 2;
}
