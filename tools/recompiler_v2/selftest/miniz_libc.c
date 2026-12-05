typedef unsigned long size_t;
static unsigned char arena[12 << 20];
static size_t arena_used;
void *malloc(size_t n) {
    n = (n + 15u) & ~15u;
    if (arena_used + n > sizeof(arena)) return 0;
    void *p = arena + arena_used; arena_used += n; return p;
}
void free(void *p) { (void)p; }
void *calloc(size_t a, size_t b) {
    size_t n = a * b; unsigned char *p = (unsigned char *)malloc(n);
    if (p) for (size_t i = 0; i < n; i++) p[i] = 0;
    return p;
}
void *realloc(void *p, size_t n) { (void)p; return malloc(n); }
void *memcpy(void *d, const void *s, size_t n) {
    unsigned char *dd = d; const unsigned char *ss = s;
    while (n--) *dd++ = *ss++;
    return d;
}
void *memmove(void *d, const void *s, size_t n) {
    unsigned char *dd = d; const unsigned char *ss = s;
    if (dd < ss) while (n--) *dd++ = *ss++;
    else { dd += n; ss += n; while (n--) *--dd = *--ss; }
    return d;
}
void *memset(void *d, int c, size_t n) {
    unsigned char *dd = d; while (n--) *dd++ = (unsigned char)c; return d;
}
int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; i++) if (x[i] != y[i]) return x[i] - y[i];
    return 0;
}
