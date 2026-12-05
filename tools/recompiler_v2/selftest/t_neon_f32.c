typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
#include <arm_neon.h>
static float32x2_t f2(float a, float b) { float v[2]; v[0]=a; v[1]=b; return vld1_f32(v); }
u32 compute(u32 seed) {
    u32 n = 0;
    float32x2_t a = f2((float)seed * 0.001f + 1.0f, (float)seed * 0.002f - 3.0f);
    float32x2_t b = f2(1.5f, 2.25f);
    vst1_f32((float *)(OUT + 1 + n), vmul_f32(a, b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vadd_f32(a, b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vsub_f32(a, b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vmla_f32(a, b, b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vmls_f32(a, b, b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vabs_f32(f2(-1.5f, 2.5f))); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vneg_f32(b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vmax_f32(a, b)); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vmin_f32(a, b)); n += 2;
    int32x2_t ci = vcvt_s32_f32(a);
    vst1_s32((int32_t *)(OUT + 1 + n), ci); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vcvt_f32_s32(ci)); n += 2;
    uint32x2_t cu = vcvt_u32_f32(vabs_f32(a));
    vst1_u32((uint32_t *)(OUT + 1 + n), cu); n += 2;
    vst1_f32((float *)(OUT + 1 + n), vcvt_f32_u32(cu)); n += 2;
    OUT[0] = n;
    return n;
}
