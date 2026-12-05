#!/usr/bin/env bash
# usage: ./difftest.sh <name>   ; expects <name>.c defining: u32 compute(u32)
set -e
name="$1"; src="$name.c"
clang --target=armv7-none-eabi -mthumb -O2 -ffreestanding -fno-omit-frame-pointer \
      -fno-vectorize -fno-slp-vectorize -fno-unroll-loops -nostdlib -c "$src" -o "$name.o"
ld.lld -flavor gnu -T link.ld "$name.o" aeabi.o guest_entry.o -o "$name.elf"
rm -rf "out_$name"
python3 ../recomp2.py --elf "$name.elf" --out "out_$name" --force-thumb > "cov_$name.txt" 2>&1
clang++ -std=c++17 -O2 -ffp-contract=off -DRC_HOST_BUILD -I "out_$name/gen" -I /tmp/opencode/src-code \
      /tmp/opencode/src-code/recomp.cpp "out_$name"/gen/*.cpp driver.cpp -o "run_$name"
ref=$(cc -O2 "$src" host_ref.c -o "ref_$name" >/dev/null 2>&1 && "./ref_$name")
got=$("./run_$name" "$name.elf" | sed -E 's/.*result=(0x[0-9a-f]+).*/\1/')
if [ "$ref" = "$got" ]; then
  echo "PASS  $name  ref=$ref"
else
  echo "FAIL  $name  ref=$ref  got=$got"
  grep -E 'UNRESOLVED|uncovered|approximate' "cov_$name.txt" || true
fi
