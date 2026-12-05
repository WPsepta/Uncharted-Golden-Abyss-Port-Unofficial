#include <stdio.h>
#include <stdint.h>
extern uint32_t compute(uint32_t);
int main(void) { printf("0x%08x\n", compute(0x1234u)); return 0; }
