set -e
# miniz (MIT/public domain) tidak di-commit: unduh bila belum ada.
BASE=https://raw.githubusercontent.com/richgel999/miniz/master
for f in miniz.c miniz.h miniz_common.h miniz_tdef.c miniz_tdef.h \
         miniz_tinfl.c miniz_tinfl.h miniz_zip.h; do
  [ -f "$f" ] || curl -fsSL -o "$f" "$BASE/$f"
done
[ -f miniz_export.h ] || printf '#pragma once\n#define MINIZ_EXPORT\n' > miniz_export.h
CFLAGS="--target=armv7-none-eabi -mthumb -O2 -ffreestanding -fno-omit-frame-pointer -fno-vectorize -fno-slp-vectorize -fno-unroll-loops -nostdlib -Ifakeinc -DMINIZ_NO_STDIO -DMINIZ_NO_TIME -DMINIZ_NO_ARCHIVE_APIS"
for f in miniz miniz_tdef miniz_tinfl miniz_libc t_miniz; do
  clang $CFLAGS -c $f.c -o mz_$f.o
done
ld.lld -flavor gnu -T link.ld mz_miniz.o mz_miniz_tdef.o mz_miniz_tinfl.o mz_miniz_libc.o mz_t_miniz.o aeabi.o qemu_vfp_entry.o -o qemu_t_miniz.elf
