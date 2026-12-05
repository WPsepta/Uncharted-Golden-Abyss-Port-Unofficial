/* Minimal ARM EABI runtime helpers needed by freestanding test builds. */
unsigned __aeabi_uidiv(unsigned a, unsigned b) {
    if (b == 0) return 0;
    unsigned q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((a >> i) & 1u);
        if (r >= b) { r -= b; q |= 1u << i; }
    }
    return q;
}
unsigned __aeabi_uidivmod(unsigned a, unsigned b) {
    if (b == 0) return 0;
    unsigned q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((a >> i) & 1u);
        if (r >= b) { r -= b; q |= 1u << i; }
    }
    register unsigned rr asm("r1") = r;
    (void)rr;
    asm volatile("" ::: "r1");
    return q;
}
int __aeabi_idiv(int a, int b) {
    unsigned ua = a < 0 ? (unsigned)(-a) : (unsigned)a;
    unsigned ub = b < 0 ? (unsigned)(-b) : (unsigned)b;
    unsigned q = __aeabi_uidiv(ua, ub);
    return ((a < 0) ^ (b < 0)) ? -(int)q : (int)q;
}
int __aeabi_idivmod(int a, int b) {
    int q = __aeabi_idiv(a, b);
    return q;
}
unsigned __aeabi_llsl(unsigned lo, unsigned hi, int sh) { return sh ? (lo << sh) | (sh > 32 ? 0 : hi >> (32 - sh)) : lo; }
float sqrtf(float x) {
    if (x <= 0.0f) return 0.0f;
    union { float f; unsigned u; } v; v.f = x;
    v.u = (v.u >> 1) + 0x1fbd1df5u;   /* tebakan awal */
    for (int i = 0; i < 4; i++) v.f = 0.5f * (v.f + x / v.f);
    return v.f;
}
