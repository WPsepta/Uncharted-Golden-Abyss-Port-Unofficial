typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
#include <arm_neon.h>
static uint8x8_t vbif8(uint8x8_t a, uint8x8_t b, uint8x8_t c) {
    uint8x8_t r = a;
    asm("vbif.8 %0, %1, %2" : "+w"(r) : "w"(b), "w"(c));
    return r;
}
static uint8x8_t vbit8(uint8x8_t a, uint8x8_t b, uint8x8_t c) {
    uint8x8_t r = a;
    asm("vbit.8 %0, %1, %2" : "+w"(r) : "w"(b), "w"(c));
    return r;
}
u32 compute(u32 seed) {
    u32 n = 0;
    uint8x8_t a = vdup_n_u8((uint8_t)seed);
    uint8x8_t b = vdup_n_u8((uint8_t)(seed >> 8) ^ 0xA5);
    vst1_u8((uint8_t *)(OUT + 1 + n), vbif8(a, b, vdup_n_u8(0xF0))); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vbit8(a, b, vdup_n_u8(0x0F))); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vbsl_u8(vdup_n_u8(0xCC), a, b)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vsli_n_u8(a, b, 3)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vsri_n_u8(a, b, 3)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vshl_n_u8(a, 2)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vshr_n_u8(a, 2)); n += 2;
    vst1_s8((int8_t *)(OUT + 1 + n), vshr_n_s8(vreinterpret_s8_u8(a), 2)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vabs_s8(vreinterpret_s8_u8(b))); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vneg_s8(vreinterpret_s8_u8(b))); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vmvn_u8(a)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vcnt_u8(a)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vclz_u8(a)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vrev16_u8(a)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vrev32_u8(a)); n += 2;
    uint8x8x2_t z = vzip_u8(a, b);
    vst1_u8((uint8_t *)(OUT + 1 + n), z.val[0]); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), z.val[1]); n += 2;
    uint8x8x2_t uz = vuzp_u8(a, b);
    vst1_u8((uint8_t *)(OUT + 1 + n), uz.val[0]); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), uz.val[1]); n += 2;
    uint8x8x2_t tr = vtrn_u8(a, b);
    vst1_u8((uint8_t *)(OUT + 1 + n), tr.val[0]); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), tr.val[1]); n += 2;
    uint16x8_t w = vmull_u8(a, b);
    vst1q_u16((uint16_t *)(OUT + 1 + n), w); n += 4;
    vst1_u8((uint8_t *)(OUT + 1 + n), vqadd_u8(a, b)); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), vqsub_u8(a, b)); n += 2;
    vst1_s8((int8_t *)(OUT + 1 + n), vqadd_s8(vreinterpret_s8_u8(a), vreinterpret_s8_u8(b))); n += 2;
    float32x2_t f = vdup_n_f32(1.5f);
    float32x2_t g = vdup_n_f32(2.25f);
    vst1_f32((float *)(OUT + 1 + n), vrsqrts_f32(f, g)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vrecps_f32(f, g)); n += 2;
    uint8x8_t s1 = a, s2 = b;
    asm("vswp %0, %1" : "+w"(s1), "+w"(s2));
    vst1_u8((uint8_t *)(OUT + 1 + n), s1); n += 2;
    vst1_u8((uint8_t *)(OUT + 1 + n), s2); n += 2;
    OUT[0] = n;
    return n;
}
