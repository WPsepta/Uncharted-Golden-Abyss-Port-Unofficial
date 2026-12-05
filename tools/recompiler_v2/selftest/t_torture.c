typedef unsigned int u32;
typedef unsigned long long u64;
typedef unsigned char u8;
#define OUT ((volatile u32 *)0x81020000u)

static u32 crc32(const u8 *p, u32 n) {
    u32 c = 0xFFFFFFFFu;
    for (u32 i = 0; i < n; i++) {
        c ^= p[i];
        for (u32 k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}
static u64 mix64(u64 x) {
    x ^= x >> 30; x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27; x *= 0x94d049bb133111ebULL;
    x ^= x >> 31;
    return x;
}
static void isort(u32 *a, u32 n) {
    for (u32 i = 1; i < n; i++) {
        u32 v = a[i], j = i;
        while (j > 0 && a[j - 1] > v) { a[j] = a[j - 1]; j--; }
        a[j] = v;
    }
}
static u32 fib(u32 n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }
static u32 strlen_(const char *s) { u32 n = 0; while (s[n]) n++; return n; }
static u32 state_machine(u32 s, u32 steps) {
    u32 acc = 0;
    for (u32 i = 0; i < steps; i++) {
        switch (s & 7u) {
        case 0: s = s * 3 + 1; acc ^= s; break;
        case 1: s = s ^ 0x9e3779b9u; acc += s >> 3; break;
        case 2: s = s + 0x85ebca6bu; acc |= s; break;
        case 3: s = s - 0xc2b2ae35u; acc ^= s << 1; break;
        case 4: s = (s << 5) | (s >> 27); acc += 7; break;
        case 5: s = s / 3u; acc ^= s * 11u; break;
        case 6: s = s % 1009u; acc += s; break;
        default: s = ~s; acc -= s; break;
        }
    }
    return acc;
}
u32 compute(u32 seed) {
    u32 n = 0;
    u8 buf[256];
    for (u32 i = 0; i < 256; i++) buf[i] = (u8)(seed * 31u + i * 7u);
    OUT[1 + n++] = crc32(buf, 256);
    u64 h = seed;
    for (u32 i = 0; i < 64; i++) h = mix64(h + i);
    OUT[1 + n++] = (u32)h; OUT[1 + n++] = (u32)(h >> 32);
    u32 arr[64];
    for (u32 i = 0; i < 64; i++) arr[i] = (seed * (i + 1)) ^ (i << 13);
    isort(arr, 64);
    OUT[1 + n++] = arr[0]; OUT[1 + n++] = arr[31]; OUT[1 + n++] = arr[63];
    OUT[1 + n++] = fib(20);
    OUT[1 + n++] = strlen_("the quick brown fox jumps over the lazy dog");
    OUT[1 + n++] = state_machine(seed, 10000);
    u32 s = 0;
    for (u32 i = 0; i < 1000; i++) s = s * 1103515245u + 12345u;
    OUT[1 + n++] = s;
    int acc = 0;
    for (int i = -100; i < 100; i++) acc += (i * i) / (i | 1);
    OUT[1 + n++] = (u32)acc;
    OUT[0] = n;
    return n;
}
