typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
#include <arm_neon.h>
u32 compute(u32 seed) {
    u32 n = 0;
    uint8x8_t a = vdup_n_u8((uint8_t)seed);
    uint8x8_t b = vdup_n_u8((uint8_t)(seed >> 8));
    uint8x8_t s = vadd_u8(a, b);
    uint8x8_t d = vsub_u8(a, b);
    uint8x8_t m = vmul_u8(a, b);
    uint8x8_t o = vorr_u8(a, b);
    uint8x8_t x = veor_u8(a, b);
    uint8x8_t e = vext_u8(a, b, 3);
    vst1_u8((uint8_t *)(OUT + 1 + n), s); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), d); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), m); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), o); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), x); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), e); n += 2;
    uint16x8_t w = vmovl_u8(a);
    vst1q_u16((uint16_t *)(OUT + 1 + n), w); n += 4;
    uint8x8_t nn = vmovn_u16(w);
    vst1_u8((uint8_t *)(OUT + 1 + n), nn); n += 2;
    uint8x8_t mx = vmax_u8(a, b);
    uint8x8_t mn = vmin_u8(a, b);
    vst1_u8((uint8_t *)(OUT + 1 + n), mx); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), mn); n += 2;
    uint8x8_t cmp = vceq_u8(a, b);
    vst1_u8((uint8_t *)(OUT + 1 + n), cmp); n += 2;
    uint8x8_t gt = vcgt_u8(a, b);
    vst1_u8((uint8_t *)(OUT + 1 + n), gt); n += 2;
    uint32x2_t p = vpadd_u32(vreinterpret_u32_u8(a), vreinterpret_u32_u8(b));
    vst1_u32((uint32_t *)(OUT + 1 + n), p); n += 2;
    OUT[0] = n;
    return n;
}
