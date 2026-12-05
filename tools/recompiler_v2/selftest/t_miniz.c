typedef unsigned int u32;
typedef unsigned char u8;
#define OUT ((volatile u32 *)0x81020000u)
#include "miniz.h"
u32 compute(u32 seed) {
    u32 n = 0;
    static u8 src[8192], cmp[16384], dec[8192];
    for (u32 i = 0; i < sizeof(src); i++) src[i] = (u8)((seed * 17u + i * 31u) ^ (i >> 3));
    mz_ulong clen = tdefl_compress_mem_to_mem(cmp, sizeof(cmp), src, sizeof(src),
                                             TDEFL_DEFAULT_MAX_PROBES | TDEFL_WRITE_ZLIB_HEADER);
    OUT[1 + n++] = (u32)clen;
    mz_ulong dlen = tinfl_decompress_mem_to_mem(dec, sizeof(dec), cmp, clen, TINFL_FLAG_PARSE_ZLIB_HEADER);
    OUT[1 + n++] = (u32)dlen;
    u32 ok = (dlen == sizeof(src)) ? 1u : 0u;
    for (u32 i = 0; ok && i < sizeof(src); i++) if (dec[i] != src[i]) ok = 0;
    OUT[1 + n++] = ok;
    u32 h = 0x811c9dc5u;
    for (u32 i = 0; i < clen; i++) { h ^= cmp[i]; h *= 16777619u; }
    OUT[1 + n++] = h;
    OUT[0] = n;
    return n;
}
