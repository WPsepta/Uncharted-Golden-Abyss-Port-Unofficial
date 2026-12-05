#!/usr/bin/env bash
# usage: ./vfptest.sh <name>
# <name>.c must define: u32 compute(u32 seed)
#   OUT[0] = number of words written after it, OUT[1..] = result words
# OUT is the fixed guest buffer 0x81020000.
set -e
name="$1"; src="$name.c"
BASE=$(dirname "$0"); cd "$BASE"

clang --target=armv7-none-eabi -mthumb -O2 -ffreestanding -fno-omit-frame-pointer \
      -fno-vectorize -fno-slp-vectorize -fno-unroll-loops -nostdlib -c "$src" -o "$name.o"
ld.lld -flavor gnu -T link.ld "$name.o" aeabi.o qemu_vfp_entry.o -o "qemu_$name.elf"
qemu-arm "./qemu_$name.elf" | python3 hexdump_words.py > "ref_$name.hex"

rm -rf "out_$name"
python3 ../recomp2.py --elf "qemu_$name.elf" --out "out_$name" --force-thumb > "cov_$name.txt" 2>&1
clang++ -std=c++17 -O2 -ffp-contract=off -DRC_HOST_BUILD -I "out_$name/gen" -I /tmp/opencode/src-code \
      /tmp/opencode/src-code/recomp.cpp "out_$name"/gen/*.cpp mem_driver.cpp -o "run_$name"
"./run_$name" "qemu_$name.elf" > "got_$name.hex"

if cmp -s "ref_$name.hex" "got_$name.hex"; then
  echo "PASS  $name  ($(wc -w < "ref_$name.hex") words)"
else
  echo "FAIL  $name"
  paste "ref_$name.hex" "got_$name.hex" | head -8
  grep -E 'UNRESOLVED|uncovered|approximate' "cov_$name.txt" || true
fi
