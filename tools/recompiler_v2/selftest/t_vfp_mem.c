typedef unsigned int u32;
#define OUT ((volatile u32 *)0x81020000u)
u32 compute(u32 seed) {
    volatile float arr[8];
    for (u32 i = 0; i < 8; i++) arr[i] = (float)(seed + i) * 0.5f;
    float sum = 0.0f;
    for (u32 i = 0; i < 8; i++) sum += arr[i];
    OUT[1] = (u32)sum;
    OUT[0] = 1;
    return 1;
}
