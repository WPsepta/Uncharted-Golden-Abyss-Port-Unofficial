#!/usr/bin/env python3
"""diff_trace.py <name>  — run the recompiled guest and qemu side by side,
align per-instruction register state and report the FIRST divergence.

Requires: <name>.c with `u32 compute(u32)`, link.ld, qemu_entry.o, trace_driver.cpp.
"""
import re
import subprocess
import sys
import os

NAME = sys.argv[1]
BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)

SRC_PATH = "/tmp/opencode/src-code"

# 1. Build the ARM reference with the syscall-based entry.
subprocess.run(
    ["clang", "--target=armv7-none-eabi", "-mthumb", "-O2", "-ffreestanding",
     "-fno-omit-frame-pointer", "-fno-vectorize", "-fno-slp-vectorize",
     "-fno-unroll-loops", "-nostdlib", "-c", f"{NAME}.c", "-o", f"{NAME}.o"],
    check=True)
subprocess.run(["ld.lld", "-flavor", "gnu", "-T", "link.ld", f"{NAME}.o",
                "qemu_entry.o", "-o", f"qemu_{NAME}.elf"], check=True)
qlog = f"qemu_{NAME}_step.log"
subprocess.run(["qemu-arm", "-one-insn-per-tb", "-d", "cpu", "-D", qlog,
                f"./qemu_{NAME}.elf"], check=True, stdout=subprocess.DEVNULL)

# 2. Recompile and build the tracing runner.
out = f"tout_{NAME}"
subprocess.run(["python3", "../recomp2.py", "--elf", f"qemu_{NAME}.elf",
                "--out", out, "--force-thumb"], check=True,
               stdout=subprocess.DEVNULL)
exe = f"trace_{NAME}"
subprocess.run(
    ["clang++", "-std=c++17", "-O2", "-DRC_HOST_BUILD", "-I", f"{out}/gen",
     "-I", SRC_PATH, f"{SRC_PATH}/recomp.cpp", f"{out}/gen/recompiled_part001.cpp",
     f"{out}/gen/recompiled_parts.cpp", "trace_driver.cpp", "-o", exe],
    check=True)
mine = subprocess.run([f"./{exe}", f"qemu_{NAME}.elf"], capture_output=True,
                     text=True, check=True).stdout.splitlines()


def parse_qemu(path):
    rows = []
    cur = {}
    for line in open(path):
        line = line.strip()
        if line.startswith("R00="):
            for k, v in re.findall(r"(R\d\d|PSR)=([0-9a-f]+)", line):
                cur[k] = int(v, 16)
        elif line.startswith("R04="):
            for k, v in re.findall(r"(R\d\d|PSR)=([0-9a-f]+)", line):
                cur[k] = int(v, 16)
        elif line.startswith("R08="):
            for k, v in re.findall(r"(R\d\d|PSR)=([0-9a-f]+)", line):
                cur[k] = int(v, 16)
        elif line.startswith("R12="):
            for k, v in re.findall(r"(R\d\d|PSR)=([0-9a-f]+)", line):
                cur[k] = int(v, 16)
        elif line.startswith("PSR="):
            cur["PSR"] = int(re.match(r"PSR=([0-9a-f]+)", line).group(1), 16)
            rows.append(dict(cur))
            cur = {}
    return rows


def parse_mine(lines):
    rows = []
    for line in lines:
        row = {k: int(v, 16) for k, v in re.findall(r"(R\d\d|PSR)=([0-9a-f]+)", line)}
        rows.append(row)
    return rows


q = parse_qemu(qlog)
m = parse_mine(mine)

# Stop at the first `svc`: qemu performs the real Linux syscall there while the
# recompiler routes it to HLE dispatch, so register state after it is expected
# to differ for reasons unrelated to instruction semantics.
svc_addr = None
dis = subprocess.run(["llvm-objdump", "-d", "--triple=thumbv7", f"qemu_{NAME}.elf"],
                     capture_output=True, text=True).stdout
for line in dis.splitlines():
    m2 = re.match(r"\s*([0-9a-f]+):.*\bsvc\b", line)
    if m2:
        svc_addr = int(m2.group(1), 16)
        break

# Compare the register state *before* each instruction. Skip stack-derived
# registers: r13 (stack pointer), r10 (platform register) and r7 (frame pointer
# = sp + constant) differ purely because the host stack lives elsewhere.
SKIP = {"R13", "R10", "R07"}
i = j = 0
diffs = 0
while i < len(q) and j < len(m):
    qa, ma = q[i].get("R15"), m[j].get("R15")
    if svc_addr is not None and qa == svc_addr:
        break
    if qa != ma:
        # One side entered a function the other did not: report and stop.
        print(f"TRACE DIVERGENCE: qemu at 0x{qa:08x}, recomp at 0x{ma:08x}")
        break
    bad = [k for k in ("R00", "R01", "R02", "R03", "R04", "R05", "R06", "R07",
                       "R08", "R09", "R11", "R12", "R14")
           if k not in SKIP and q[i].get(k) != m[j].get(k)]
    qn = (q[i]["PSR"] >> 31) & 1
    mn = (m[j]["PSR"] >> 31) & 1
    qz = (q[i]["PSR"] >> 30) & 1
    mz = (m[j]["PSR"] >> 30) & 1
    qc = (q[i]["PSR"] >> 29) & 1
    mc = (m[j]["PSR"] >> 29) & 1
    qv = (q[i]["PSR"] >> 28) & 1
    mv = (m[j]["PSR"] >> 28) & 1
    if (qn, qz, qc, qv) != (mn, mz, mc, mv):
        bad.append("FLAGS")
    if bad:
        diffs += 1
        print(f"DIVERGE at pc=0x{qa:08x}")
        for k in bad:
            if k == "FLAGS":
                print(f"   flags qemu=N{qn}Z{qz}C{qc}V{qv}  recomp=N{mn}Z{mz}C{mc}V{mv}")
            else:
                print(f"   {k}: qemu=0x{q[i][k]:08x}  recomp=0x{m[j][k]:08x}")
        if diffs >= 8:
            break
    i += 1
    j += 1

if diffs == 0 and (i == len(q) == len(m) or svc_addr is not None):
    print(f"TRACE MATCH  {NAME}: {i} instructions identical" + (" (up to svc)" if svc_addr is not None else ""))
elif diffs == 0:
    print(f"TRACE PARTIAL {NAME}: compared {min(i, j)} of qemu {len(q)} / recomp {len(m)}")
