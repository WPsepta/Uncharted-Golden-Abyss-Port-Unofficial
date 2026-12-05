#!/usr/bin/env bash
# usage: ./schedtest.sh <name>
# <name>.c defines u32 compute(u32) and writes result words to OUT:
#   OUT[0] = count, OUT[1..] = values.
# Runs only on our scheduler runtime (qemu cannot provide the HLE syscalls)
# and checks the values the guest computed.
set -e
name="$1"; src="$name.c"
BASE=$(dirname "$0"); cd "$BASE"
CFLAGS="--target=armv7-none-eabi -mthumb -O2 -ffreestanding -fno-omit-frame-pointer -fno-vectorize -fno-slp-vectorize -fno-unroll-loops -nostdlib"
clang $CFLAGS -c "$src" -o "$name.o"
ld.lld -flavor gnu -T link.ld "$name.o" aeabi.o qemu_vfp_entry.o -o "test_$name.elf"
rm -rf "out_$name"
python3 ../recomp2.py --elf "test_$name.elf" --out "out_$name" --force-thumb --hle-sched > "cov_$name.txt" 2>&1
clang++ -std=c++17 -O2 -ffp-contract=off -DRC_HOST_BUILD -pthread -I "out_$name/gen" -I /tmp/opencode/src-code \
      -I ../runtime /tmp/opencode/src-code/recomp.cpp ../runtime/rc_sched.cpp \
      "out_$name"/gen/*.cpp sched_driver.cpp -o "run_$name"
timeout 60 "./run_$name" "test_$name.elf" > "got_$name.hex" || { echo "FAIL  $name (timeout/crash)"; exit 1; }
expected="$2"
got=$(tr '\n' ' ' < "got_$name.hex")
if [ "$got" = "$expected" ]; then
  echo "PASS  $name  ($got)"
else
  echo "FAIL  $name"
  echo "  expected: $expected"
  echo "  got     : $got"
fi
