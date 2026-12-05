ENTRY(_start)
SECTIONS {
  . = 0x81000000;
  .text : { *(.text*) }
  . = 0x81010000;
  .rodata : { *(.rodata*) }
  . = 0x81020000;
  .outbuf : { *(.outbuf) }
  .data : { *(.data*) }
  .bss : { *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) *(.note*) }
}
