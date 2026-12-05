typedef unsigned int u32;
u32 compute(u32 seed) {
    u32 d = seed;
    switch (d & 7u) {
      case 0: d += 3u; break;
      case 1: d += 9u; break;
      case 2: d *= 3u; break;
      case 3: d ^= 0xdeadc0deu; break;
      case 4: d -= 7u; break;
      case 5: d |= 0x8000u; break;
      case 6: d &= 0x0f0f0f0fu; break;
      default: d = ~d; break;
    }
    return d;
}
