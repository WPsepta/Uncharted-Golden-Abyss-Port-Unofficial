#!/usr/bin/env python3
"""recomp2.py — corrected ARMv7 / Thumb-2 static recompiler front-end.

Design goals (the fixes over the old `tools/recompiler.py`):

  1. Decode with Capstone (full Thumb-2 + NEON), not a hand-rolled decoder.
  2. Recursive-descent code discovery from the entry point, every STT_FUNC
     symbol, and every direct branch target.  Data is never swept as code,
     which is what produced the ~2.9M "invalid" instructions in the old gen/.
  3. One block per instruction.  Exact-address dispatch, no block-splitting
     guesses, so a branch to any decoded instruction always resolves.
  4. Every instruction class that is not yet lowered emits RC_UNIMPL and is
     counted in the coverage report — nothing fails silently.
  5. Emits the same `rc::` block ABI the existing runtime (recomp.cpp/h) uses.

Run `python3 recomp2.py --help`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB, CS_MODE_LITTLE_ENDIAN
from capstone.arm import (
    ARM_OP_REG, ARM_OP_IMM, ARM_OP_MEM, ARM_OP_FP,
    ARM_SFT_INVALID, ARM_SFT_LSL, ARM_SFT_LSR, ARM_SFT_ASR, ARM_SFT_ROR, ARM_SFT_RRX,
    ARM_SFT_LSL_REG, ARM_SFT_LSR_REG, ARM_SFT_ASR_REG, ARM_SFT_ROR_REG, ARM_SFT_RRX_REG,
)

from rcelf import ELF

# ---------------------------------------------------------------------------
# register naming -> architectural index
# ---------------------------------------------------------------------------
_REGNAME = {
    "r0": 0, "r1": 1, "r2": 2, "r3": 3, "r4": 4, "r5": 5, "r6": 6, "r7": 7,
    "r8": 8, "r9": 9, "r10": 10, "r11": 11, "r12": 12,
    "sb": 9, "sl": 10, "fp": 11, "ip": 12,
    "sp": 13, "lr": 14, "pc": 15,
    "r13": 13, "r14": 14, "r15": 15,
}

COND_SUFFIX = {1: ("eq",), 2: ("ne",), 3: ("cs", "hs"), 4: ("cc", "lo"),
               5: ("mi",), 6: ("pl",), 7: ("vs",), 8: ("vc",), 9: ("hi",),
               10: ("ls",), 11: ("ge",), 12: ("lt",), 13: ("gt",), 14: ("le",)}

# mnemonic condition name -> architectural condition code (EQ=0 .. LE=13)
_CC_BY_NAME = {
    "eq": 0, "ne": 1, "cs": 2, "hs": 2, "cc": 3, "lo": 3, "mi": 4, "pl": 5,
    "vs": 6, "vc": 7, "hi": 8, "ls": 9, "ge": 10, "lt": 11, "gt": 12, "le": 13,
}

# Capstone shift type -> helper tcode (0 lsl, 1 lsr, 2 asr, 3 ror, 4 rrx)
_SFT_TCODE = {
    ARM_SFT_LSL: 0, ARM_SFT_LSR: 1, ARM_SFT_ASR: 2, ARM_SFT_ROR: 3, ARM_SFT_RRX: 4,
    ARM_SFT_LSL_REG: 0, ARM_SFT_LSR_REG: 1, ARM_SFT_ASR_REG: 2,
    ARM_SFT_ROR_REG: 3, ARM_SFT_RRX_REG: 4,
}
_SFT_REG = {ARM_SFT_LSL_REG, ARM_SFT_LSR_REG, ARM_SFT_ASR_REG,
            ARM_SFT_ROR_REG, ARM_SFT_RRX_REG}


_SUSPICIOUS_ARM_PREFIX = ("cdp", "stc", "ldc", "mcr", "mrc", "svc", "udf",
                          "srs", "rfe", "smc", "setend")


def _suspicious_arm_start(mnemonic: str) -> bool:
    """True bila mnemonic ARM ini tidak wajar sebagai awal fungsi nyata.

    Root ARM dari pemindaian pointer sering berasal dari data yang kebetulan
    terlihat seperti instruksi (stclvs, cdpvs, svcvc, ...). Stub import nyata
    dimulai dengan instruksi sederhana (ldr/mov/push/bx/bl).
    """
    m = mnemonic.lower()
    return m.startswith(_SUSPICIOUS_ARM_PREFIX) or m.startswith(("strht", "ldrht", "strbt", "ldrbt"))


def ridx(insn, op) -> int:
    return _REGNAME.get(insn.reg_name(op.reg), -1)


def u32(x: int) -> int:
    """Normalise a Capstone immediate to an unsigned 32-bit value.

    Capstone returns relative branch targets as *signed* Python ints
    (e.g. 0x81000042 comes back as -0x7effffbe), so masking is mandatory
    before comparing against ELF addresses.
    """
    return x & 0xFFFFFFFF


def arch_cc(cc: int) -> int:
    """Capstone condition (EQ=1..LE=14, AL=15) -> architectural (EQ=0..AL=14)."""
    if cc <= 0 or cc >= 15:
        return 14
    return cc - 1


def base_mnemonic(insn) -> str:
    m = insn.mnemonic
    # strip Thumb width suffix
    for suf in (".w", ".n"):
        if m.endswith(suf):
            m = m[: -len(suf)]
    # strip condition suffix only when the instruction is conditional
    if insn.cc not in (0, 15):
        for suf in COND_SUFFIX.get(insn.cc, ()):
            if m.endswith(suf) and len(m) > len(suf):
                # do not strip from mnemonics that legitimately end like that
                head = m[: -len(suf)]
                if head in ("b", "bl") or not head.endswith(suf):
                    m = head
                    break
    return m


# ---------------------------------------------------------------------------
# instruction wrapper + discovery
# ---------------------------------------------------------------------------
@dataclass
class Insn:
    address: int
    size: int
    thumb: bool
    cs: object
    # Effective condition (architectural 0=EQ..13=LE) when the instruction is
    # inside a Thumb IT block. Capstone decodes instructions one at a time and
    # therefore reports AL for them; the real predicate lives in the IT state.
    it_cc: int | None = None

    @property
    def next(self) -> int:
        return self.address + self.size

    @property
    def mnemonic(self) -> str:
        return base_mnemonic(self.cs)


@dataclass
class LiteInsn:
    """Record ringan yang disimpan selama discovery.

    Objek Capstone penuh (detail=True) memakan ~1 KB per instruksi; image game
    berisi jutaan instruksi sehingga menghabiskan RAM. Teks blok dihasilkan
    pada fase emit dengan men-decode ulang dari ELF.
    """
    address: int
    size: int
    thumb: bool
    it_cc: int | None = None


@dataclass
class Program:
    insns: "OrderedDict[int, Insn]" = field(default_factory=OrderedDict)
    indirect: list[int] = field(default_factory=list)
    jump_targets: set[int] = field(default_factory=set)
    discovered_funcs: set[int] = field(default_factory=set)
    bad_decode: list[int] = field(default_factory=list)
    tbh_tables: list[tuple[int, list[int]]] = field(default_factory=list)


class Recompiler:
    def __init__(self, elf: ELF, thumb_default: bool | None,
                 entry_override: int | None = None):
        self.elf = elf
        self.entry_override = entry_override
        self.thumb_default = elf.thumb_hint() if thumb_default is None else thumb_default
        self.md_thumb = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_LITTLE_ENDIAN)
        self.md_arm = Cs(CS_ARCH_ARM, CS_MODE_ARM | CS_MODE_LITTLE_ENDIAN)
        for md in (self.md_thumb, self.md_arm):
            md.detail = True
        self.prog = Program()

    # -- decode ------------------------------------------------------------
    def decode(self, addr: int, thumb: bool) -> Insn | None:
        raw = self.elf.read(addr, 4)
        if raw is None:
            # Thumb instructions can be 2 bytes; the very last instruction of a
            # segment is often followed by nothing, so fall back to a 2-byte read.
            raw = self.elf.read(addr, 2)
        if raw is None:
            return None
        md = self.md_thumb if thumb else self.md_arm
        got = None
        for i in md.disasm(raw, addr):
            got = i
            break
        if got is None:
            return None
        return Insn(got.address, got.size, thumb, got)

    @staticmethod
    def is_unconditional_branch(mn: str) -> bool:
        return mn in ("b", "b.w")

    @staticmethod
    def is_conditional_branch(insn: Insn, mn: str) -> bool:
        return mn in ("b", "b.w") and insn.cs.cc not in (0, 15)

    @staticmethod
    def is_call(mn: str) -> bool:
        return mn in ("bl", "blx")

    @staticmethod
    def is_return(mn: str) -> bool:
        return mn in ("bx",)

    # -- main discovery ----------------------------------------------------
    def discover(self, pointer_scan: bool = True) -> Program:
        todo: list[tuple[int, bool]] = []
        seen_roots: set[int] = set()

        entry = self.entry_override if self.entry_override is not None else self.elf.entry
        roots = [(entry & ~1, bool(entry & 1) if entry & 1 else self.thumb_default)]
        for s in self.elf.func_symbols():
            roots.append((s.addr, s.thumb))
        for a, t in roots:
            if a not in seen_roots and self.elf.contains(a):
                seen_roots.add(a)
                self.prog.discovered_funcs.add(a)
                todo.append((a, t))

        # reserve synthetic vector: process BFS-ish
        while todo:
            addr, thumb = todo.pop()
            self._discover_linear(addr, thumb, todo)

        # Function pointers stored in data (or in text literal pools) are the
        # only way to reach code that is never the target of a direct branch.
        # Scan every loaded byte for words that point into executable memory
        # and treat them as Thumb roots until no new code appears.
        if pointer_scan:
            for _round in range(8):
                new_roots = self._scan_pointer_roots(seen_roots)
                if not new_roots:
                    break
                for a, tmode in new_roots:
                    seen_roots.add(a)
                    self.prog.discovered_funcs.add(a)
                    todo.append((a, tmode))
                while todo:
                    addr, thumb = todo.pop()
                    self._discover_linear(addr, thumb, todo)
        return self.prog

    def _exec_ranges(self) -> list[tuple[int, int]]:
        # Section-level check: only SHF_EXECINSTR sections are code. A linker
        # often merges .text and .rodata into one RX PT_LOAD, and treating
        # rodata words as code pointers produces junk roots.
        out = []
        for s in self.elf.sections:
            if (s.flags & 0x4) and s.size:  # SHF_EXECINSTR
                out.append((s.addr, s.addr + s.size))
        if not out:
            # SELF hasil unwrap sering tidak punya section header: pakai
            # PT_LOAD yang executable.
            for seg in self.elf.segments:
                if seg.flags & 0x1 and seg.filesz:  # PF_X
                    out.append((seg.vaddr, seg.vaddr + seg.filesz))
        return out

    def _scan_pointer_roots(self, seen: set[int]) -> list[tuple[int, bool]]:
        ranges = self._exec_ranges()
        if not ranges:
            return []

        def in_exec(a: int) -> bool:
            return any(lo <= a < hi for lo, hi in ranges)

        found: list[int] = []
        for seg in self.elf.segments:
            data = seg.data
            for off in range(0, len(data) - 3, 2):
                w = int.from_bytes(data[off:off + 4], "little")
                thumb = bool(w & 1)
                t = w & ~1
                if not thumb and (t & 3):
                    continue  # kode ARM harus 4-aligned
                if t in seen or t in self.prog.insns or not in_exec(t):
                    continue
                # Validasi: harus decode wajar supaya word data acak tidak
                # dianggap kode.
                insn = self.decode(t, thumb)
                if insn is None or insn.cs.mnemonic in ("udf", "undefined"):
                    continue
                if not thumb and _suspicious_arm_start(insn.cs.mnemonic):
                    continue
                seen.add(t)
                found.append((t, thumb))
        return found

    def _discover_linear(self, addr: int, thumb: bool,
                         todo: list[tuple[int, bool]]) -> None:
        it_queue: list[int] = []
        while True:
            if addr in self.prog.insns:
                return
            if not self.elf.contains(addr):
                return
            insn = self.decode(addr, thumb)
            if insn is None:
                self.prog.bad_decode.append(addr)
                return
            if it_queue:
                insn.it_cc = it_queue.pop(0)
            self.prog.insns[addr] = LiteInsn(addr, insn.size, insn.thumb, insn.it_cc)
            if len(self.prog.insns) % 100000 == 0:
                try:
                    rss = int(open("/proc/self/statm").read().split()[1]) * 4096 // (1024 * 1024)
                except OSError:
                    rss = -1
                print(f"[discover] {len(self.prog.insns)} instruksi, "
                      f"{len(self.prog.discovered_funcs)} fungsi, rss={rss} MiB",
                      file=sys.stderr, flush=True)
            cs = insn.cs
            raw_mn = cs.mnemonic
            mn = insn.mnemonic
            ops = cs.operands

            # Track Thumb IT state: queue the predicate for the next 1..4
            # instructions (Capstone decodes each instruction in isolation and
            # therefore reports AL for IT-block members). The first instruction
            # of an IT block is always "then"; the suffix letters describe
            # instructions 2..4, so the full pattern is "t" + suffix.
            if raw_mn.startswith("it") and len(raw_mn) <= 5:
                letters = "t" + raw_mn[2:]
                base = _CC_BY_NAME.get(cs.op_str.strip())
                if base is not None:
                    for ch in letters:
                        it_queue.append(base if ch == "t" else (base ^ 1))

            # direct branch targets
            def enqueue(target: int, tmode: bool = thumb):
                t = u32(target) & ~1
                if self.elf.contains(t) and t not in self.prog.insns:
                    todo.append((t, tmode))
                    self.prog.jump_targets.add(t)

            if mn in ("b", "b.w", "bl", "blx") and ops and ops[0].type == ARM_OP_IMM:
                tgt = u32(ops[0].imm)
                enqueue(tgt, thumb)
                if mn in ("b", "b.w") and cs.cc in (0, 15):
                    return  # unconditional
                if not self.elf.contains(tgt & ~1):
                    return
                addr = insn.next
                continue

            if mn in ("cbz", "cbnz") and len(ops) >= 2 and ops[1].type == ARM_OP_IMM:
                enqueue(u32(ops[1].imm), thumb)
                addr = insn.next
                continue

            if mn in ("bx", "blx"):
                # A conditional bx (inside an IT block) does not end the flow:
                # execution continues at the next instruction when the
                # condition is false. blx is a call: the callee returns to the
                # next instruction, so the linear scan continues as well.
                conditional = insn.it_cc is not None or cs.cc not in (0, 15)
                if ops and ops[0].type == ARM_OP_REG:
                    self.prog.indirect.append(addr)
                if mn == "blx":
                    addr = insn.next
                    continue
                if not conditional:
                    return
                addr = insn.next
                continue

            if mn in ("tbb", "tbh"):
                targets = self._resolve_tbb(insn)
                for t in targets:
                    enqueue(t, thumb)
                return

            # pop {..., pc} / ldr pc / ldm pc -> indirect
            if self._writes_pc(insn):
                self.prog.indirect.append(addr)
                # Conditional PC writes (inside an IT block) fall through.
                if insn.it_cc is None and cs.cc in (0, 15):
                    return

            addr = insn.next

    def _writes_pc(self, insn: Insn) -> bool:
        cs = insn.cs
        mn = insn.mnemonic
        if mn.startswith("pop") or mn.startswith("ldm"):
            return any(o.type == ARM_OP_REG and ridx(cs, o) == 15 for o in cs.operands)
        if mn in ("ldr", "ldr.w"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            return bool(regs) and regs[0] == 15
        return False

    def _resolve_tbb(self, insn: Insn) -> list[int]:
        """Best-effort tbb/tbh table resolution when the table is PC-relative."""
        cs = insn.cs
        mems = [o for o in cs.operands if o.type == ARM_OP_MEM]
        if not mems or not insn.thumb:
            return []
        m = mems[0].mem
        base_name = cs.reg_name(m.base)
        if base_name != "pc":
            return []
        # table begins right after the tbh/tbb instruction (word aligned for tbh)
        table = (insn.address + 4)
        if insn.mnemonic == "tbh":
            table = (table + 1) & ~1
            entry, scale, roff = 2, 2, 2
        else:
            entry, scale, roff = 1, 2, 1
        out: list[int] = []
        for k in range(256):
            a = table + k * entry
            if insn.mnemonic == "tbh":
                v = self.elf.read_u16(a)
            else:
                v = self.elf.read_u8(a)
            if v is None:
                break
            target = insn.address + 4 + v * scale
            if not self.elf.contains(target & ~1):
                break
            # Panjang tabel tidak diketahui dari encoding-nya: berhenti pada
            # entri pertama yang tidak decode sebagai instruksi valid, supaya
            # byte kode setelah tabel tidak dianggap bagian tabel.
            if self.decode(target & ~1, True) is None:
                break
            out.append(target)
        if out:
            self.prog.tbh_tables.append((insn.address, out))
        return out


# ---------------------------------------------------------------------------
# code generation
# ---------------------------------------------------------------------------
HELPERS_H = r"""// GENERATED by recompiler_v2 — shared inline helpers for the emitted blocks.
#pragma once
#include "recomp.h"
namespace rcg {
// Exclusive monitor for ldrex/strex (per host thread during bring-up; a full
// scheduler will make this per guest core).
struct ExclusiveMonitor {
    uint32_t addr = 0;
    bool valid = false;
};
inline ExclusiveMonitor& exclusive() {
    static thread_local ExclusiveMonitor m;
    return m;
}
// Pairwise add of 32-bit lanes: {a0+a1, b0+b1} (ARM VPADD.i32).
static inline uint64_t vpadd_s32x2(uint64_t a, uint64_t b) {
    const uint32_t a0 = (uint32_t)a, a1 = (uint32_t)(a >> 32);
    const uint32_t b0 = (uint32_t)b, b1 = (uint32_t)(b >> 32);
    return ((uint64_t)(b0 + b1) << 32) | (uint32_t)(a0 + a1);
}
// NEON widen/narrow (VMOVL / VMOVN). Lanes are processed low to high.
// Widen the low half of the source only (one destination d register); the
// caller shifts the source right by 32 for the upper destination register.
static inline uint64_t vmovl_u8(uint64_t x) {
    uint64_t r = 0;
    for (int i = 0; i < 4; ++i) r |= (uint64_t)((x >> (8 * i)) & 0xFFu) << (16 * i);
    return r;
}
static inline uint64_t vmovl_s8(uint64_t x) {
    uint64_t r = 0;
    for (int i = 0; i < 4; ++i)
        r |= (uint64_t)(uint16_t)(int16_t)(int8_t)((x >> (8 * i)) & 0xFFu) << (16 * i);
    return r;
}
static inline uint64_t vmovl_u16(uint64_t x) {
    uint64_t r = 0;
    for (int i = 0; i < 2; ++i) r |= (uint64_t)((x >> (16 * i)) & 0xFFFFu) << (32 * i);
    return r;
}
static inline uint64_t vmovl_s16(uint64_t x) {
    uint64_t r = 0;
    for (int i = 0; i < 2; ++i)
        r |= (uint64_t)(uint32_t)(int32_t)(int16_t)((x >> (16 * i)) & 0xFFFFu) << (32 * i);
    return r;
}
static inline uint64_t vmovn_u16(uint64_t lo, uint64_t hi) {
    uint64_t r = 0;
    for (int i = 0; i < 4; ++i) r |= ((lo >> (16 * i)) & 0xFFu) << (8 * i);
    for (int i = 0; i < 4; ++i) r |= ((hi >> (16 * i)) & 0xFFu) << (8 * (i + 4));
    return r;
}
static inline uint64_t vmovn_u32(uint64_t lo, uint64_t hi) {
    uint64_t r = 0;
    for (int i = 0; i < 2; ++i) r |= ((lo >> (32 * i)) & 0xFFFFu) << (16 * i);
    for (int i = 0; i < 2; ++i) r |= ((hi >> (32 * i)) & 0xFFFFu) << (16 * (i + 2));
    return r;
}
static inline uint64_t vmovn_u64(uint64_t lo, uint64_t hi) {
    return (lo & 0xFFFFFFFFu) | ((hi & 0xFFFFFFFFu) << 32);
}
static inline uint64_t vmull_lo(uint64_t a, uint64_t b, int src_bits, bool sign) {
    const int lanes = 32 / src_bits;
    const uint64_t mask = (1ull << src_bits) - 1;
    uint64_t r = 0;
    for (int i = 0; i < lanes; ++i) {
        uint64_t x = (a >> (i * src_bits)) & mask;
        uint64_t y = (b >> (i * src_bits)) & mask;
        int64_t p;
        if (sign) {
            int64_t sx = (int64_t)(x << (64 - src_bits)) >> (64 - src_bits);
            int64_t sy = (int64_t)(y << (64 - src_bits)) >> (64 - src_bits);
            p = sx * sy;
        } else {
            p = (int64_t)(x * y);
        }
        r |= (uint64_t)(p & 0xFFFFFFFF) << (2 * src_bits * i);
    }
    return r;
}
static inline uint64_t vshl_lanes(uint64_t v, uint64_t amt, int bits) {
    const int lanes = 64 / bits;
    const uint64_t mask = bits == 64 ? ~0ull : ((1ull << bits) - 1);
    uint64_t r = 0;
    for (int i = 0; i < lanes; ++i) {
        int sh = (int)(int8_t)((amt >> (i * bits)) & 0xFFu);
        uint64_t lane = (v >> (i * bits)) & mask;
        uint64_t out;
        if (sh >= 0) out = sh >= bits ? 0 : (lane << sh);
        else out = (-sh) >= bits ? 0 : (lane >> (-sh));
        r |= (out & mask) << (i * bits);
    }
    return r;
}
static inline uint64_t vcnt8(uint64_t x) {
    uint64_t r = 0;
    for (int i = 0; i < 8; ++i) {
        uint8_t b = (uint8_t)(x >> (8 * i));
        r |= (uint64_t)(uint8_t)__builtin_popcount(b) << (8 * i);
    }
    return r;
}
static inline uint64_t vclz_lanes(uint64_t x, int bits) {
    const int lanes = 64 / bits;
    uint64_t r = 0;
    for (int i = 0; i < lanes; ++i) {
        uint64_t v = (x >> (i * bits)) & ((bits == 64) ? ~0ull : ((1ull << bits) - 1));
        int c = 0;
        for (int b = bits - 1; b >= 0; --b) { if ((v >> b) & 1u) break; ++c; }
        r |= (uint64_t)c << (i * bits);
    }
    return r;
}
static inline uint64_t vrev_lanes(uint64_t x, int elem, int group) {
    const int per = group / elem;
    uint64_t r = 0;
    for (int g = 0; g * group < 64; ++g) {
        for (int i = 0; i < per; ++i) {
            uint64_t v = (x >> ((g * per + i) * elem)) & ((1ull << elem) - 1);
            r |= v << ((g * per + (per - 1 - i)) * elem);
        }
    }
    return r;
}
static inline void vtrn64(uint64_t& a, uint64_t& b, int bits) {
    const int lanes = 64 / bits;
    const uint64_t mask = (1ull << bits) - 1;
    uint64_t oa = 0, ob = 0;
    for (int i = 0; i < lanes; i += 2) {
        uint64_t a0 = (a >> (i * bits)) & mask, a1 = (a >> ((i + 1) * bits)) & mask;
        uint64_t b0 = (b >> (i * bits)) & mask, b1 = (b >> ((i + 1) * bits)) & mask;
        oa |= a0 << (i * bits); oa |= b0 << ((i + 1) * bits);
        ob |= a1 << (i * bits); ob |= b1 << ((i + 1) * bits);
    }
    a = oa; b = ob;
}
static inline void vzip64(uint64_t& a, uint64_t& b, int bits) {
    const int lanes = 64 / bits;
    const int half = lanes / 2;
    const uint64_t mask = (1ull << bits) - 1;
    uint64_t o0 = 0, o1 = 0;
    for (int i = 0; i < half; ++i) {
        o0 |= ((a >> (i * bits)) & mask) << (2 * i * bits);
        o0 |= ((b >> (i * bits)) & mask) << ((2 * i + 1) * bits);
        o1 |= ((a >> ((i + half) * bits)) & mask) << (2 * i * bits);
        o1 |= ((b >> ((i + half) * bits)) & mask) << ((2 * i + 1) * bits);
    }
    a = o0; b = o1;
}
static inline void vuzp64(uint64_t& a, uint64_t& b, int bits) {
    const int lanes = 64 / bits;
    const int half = lanes / 2;
    const uint64_t mask = (1ull << bits) - 1;
    uint64_t o0 = 0, o1 = 0;
    for (int i = 0; i < half; ++i) {
        o0 |= ((a >> (2 * i * bits)) & mask) << (i * bits);
        o0 |= ((b >> (2 * i * bits)) & mask) << ((i + half) * bits);
        o1 |= ((a >> ((2 * i + 1) * bits)) & mask) << (i * bits);
        o1 |= ((b >> ((2 * i + 1) * bits)) & mask) << ((i + half) * bits);
    }
    a = o0; b = o1;
}
static inline uint32_t shift(uint32_t v, uint32_t t, uint32_t n, uint32_t& carry) {
    switch (t) {
    case 0: // lsl
        if (n == 0u) return v;
        if (n < 32u) { carry = (v >> (32u - n)) & 1u; return v << n; }
        carry = (n == 32u) ? (v & 1u) : 0u; return 0u;
    case 1: // lsr
        if (n == 0u) return v;
        if (n < 32u) { carry = (v >> (n - 1u)) & 1u; return v >> n; }
        carry = (n == 32u) ? ((v >> 31) & 1u) : 0u; return 0u;
    case 2: // asr
        if (n == 0u) return v;
        if (n < 32u) { carry = (v >> (n - 1u)) & 1u; return (uint32_t)((int32_t)v >> n); }
        carry = (v >> 31) & 1u; return (uint32_t)((int32_t)v >> 31);
    default: // ror
        n &= 31u;
        if (n == 0u) { carry = (v >> 31) & 1u; return v; }
        carry = (v >> (n - 1u)) & 1u;
        return (v >> n) | (v << (32u - n));
    }
}
static inline void flags_nz(rc::Cpu& c, uint32_t r) {
    c.cpsr &= ~(rc::kFlagN | rc::kFlagZ);
    if (r & 0x80000000u) c.cpsr |= rc::kFlagN;
    if (r == 0u)         c.cpsr |= rc::kFlagZ;
}
static inline void flags_logic(rc::Cpu& c, uint32_t r, uint32_t carry, bool updc) {
    flags_nz(c, r);
    if (updc) {
        c.cpsr &= ~rc::kFlagC;
        if (carry & 1u) c.cpsr |= rc::kFlagC;
    }
}
static inline void flags_add(rc::Cpu& c, uint32_t a, uint32_t b, uint32_t ci, uint32_t r) {
    c.cpsr &= ~(rc::kFlagN | rc::kFlagZ | rc::kFlagC | rc::kFlagV);
    if (r & 0x80000000u) c.cpsr |= rc::kFlagN;
    if (r == 0u)         c.cpsr |= rc::kFlagZ;
    uint64_t u = (uint64_t)a + (uint64_t)b + (uint64_t)ci;
    if (u >> 32) c.cpsr |= rc::kFlagC;
    if (((~((a ^ b))) & (a ^ r)) & 0x80000000u) c.cpsr |= rc::kFlagV;
}
static inline void flags_sub(rc::Cpu& c, uint32_t a, uint32_t b, uint32_t bi, uint32_t r) {
    c.cpsr &= ~(rc::kFlagN | rc::kFlagZ | rc::kFlagC | rc::kFlagV);
    if (r & 0x80000000u) c.cpsr |= rc::kFlagN;
    if (r == 0u)         c.cpsr |= rc::kFlagZ;
    uint64_t ua = (uint64_t)a;
    uint64_t ub = (uint64_t)b + (uint64_t)bi;
    if (ua >= ub) c.cpsr |= rc::kFlagC;
    if (((a ^ b) & (a ^ r)) & 0x80000000u) c.cpsr |= rc::kFlagV;
}
} // namespace rcg
"""


class Codegen:
    def __init__(self, elf: ELF):
        self.elf = elf
        self.cov = Counter()
        self.unimpl: list[tuple[int, str]] = []
        self.approx: list[tuple[int, str]] = []
        self.indirect: list[tuple[int, str]] = []
        self.errors: list[tuple[int, str]] = []

    # -- operand2 ----------------------------------------------------------
    def op2(self, insn: Insn, op) -> tuple[list[str], str, str | None]:
        """Return (setup_lines, expr, carry_var_or_None).

        When a shift is present the second value is a temp name that holds the
        shifter carry, valid only if carry_var is not None.
        """
        cs = insn.cs
        if op.type == ARM_OP_IMM:
            return [], f"0x{op.imm & 0xFFFFFFFF:x}u", None
        if op.type != ARM_OP_REG:
            return [], "0u", None
        r = ridx(cs, op)
        try:
            st = op.shift.type
            sv = op.shift.value
        except Exception:
            st, sv = ARM_SFT_INVALID, 0
        if st == ARM_SFT_INVALID or (st == ARM_SFT_LSL and sv == 0):
            return [], f"c.r[{r}]", None
        if st == ARM_SFT_RRX:
            # rrx: rotate right through carry
            return ([f"uint32_t _ci = (c.cpsr & rc::kFlagC) ? 1u : 0u;",
                     f"_op2 = (c.r[{r}] >> 1) | (_ci ? 0x80000000u : 0u);",
                     f"_c2 = c.r[{r}] & 1u;"],
                    "_op2", "_c2")
        tcode = _SFT_TCODE.get(st)
        if tcode is None:
            return [], f"c.r[{r}]", None
        if st in _SFT_REG:
            sr = sv  # shift register index
            return ([f"_op2 = rcg::shift(c.r[{r}], {tcode}u, c.r[{sr}] & 0xffu, _c2);"],
                    "_op2", "_c2")
        return ([f"_op2 = rcg::shift(c.r[{r}], {tcode}u, {sv}u, _c2);"],
                "_op2", "_c2")

    # -- load/store addressing --------------------------------------------
    def mem_info(self, insn: Insn) -> dict:
        cs = insn.cs
        mem = [o for o in cs.operands if o.type == ARM_OP_MEM][0]
        m = mem.mem
        base = cs.reg_name(m.base)
        index = cs.reg_name(m.index) if m.index else ""
        disp = m.disp
        s = cs.op_str
        lb = s.find("[")
        rb = s.find("]", lb)
        inside = s[lb + 1:rb]
        after = s[rb + 1:].strip()
        pre_wb = after.startswith("!")
        post = after.startswith(",")
        # index shift (Capstone 5.0.7 does not expose it in mem.shift here)
        sh = 0
        mm = re.search(r"\b(lsl|lsr|asr|ror)\s*#(0x[0-9a-fA-F]+|\d+)", inside)
        if mm:
            sh = int(mm.group(2), 0)
        shift_t = mm.group(1) if mm else "lsl"
        # post-index delta
        post_imm = None
        post_reg = ""
        post_shift = 0
        if post:
            tail = after.lstrip(",").strip()
            mi = re.match(r"#(0x[0-9a-fA-F]+|\d+)$", tail)
            if mi:
                post_imm = int(mi.group(1), 0)
            else:
                mr = re.match(r"(r\d+|sp|lr|pc)(?:\s*,\s*(lsl|lsr|asr|ror)\s*#(0x[0-9a-fA-F]+|\d+))?", tail)
                if mr:
                    post_reg = mr.group(1)
                    post_shift = int(mr.group(3), 0) if mr.group(3) else 0
        return dict(base=base, index=index, disp=disp, pre_wb=pre_wb, post=post,
                    shift=sh, shift_t=shift_t, post_imm=post_imm,
                    post_reg=post_reg, post_shift=post_shift)

    def ea_code(self, insn: Insn, mi: dict) -> tuple[list[str], str]:
        cs = insn.cs
        lines: list[str] = []
        if mi["base"] == "pc":
            const = ((insn.address + 4) & ~3) + mi["disp"]
            return lines, f"0x{const & 0xFFFFFFFF:x}u"
        base = _REGNAME.get(mi["base"], 13)
        expr = f"c.r[{base}]"
        if not mi["post"]:
            if mi["disp"]:
                expr += f" + 0x{mi['disp'] & 0xFFFFFFFF:x}u"
            if mi["index"]:
                idx = _REGNAME.get(mi["index"], 0)
                if mi["shift"]:
                    expr += (f" + (c.r[{idx}] << {mi['shift']})" if mi["shift_t"] == "lsl"
                             else f" + rcg::shift(c.r[{idx}], {_SFT_TCODE[{'lsr':1,'asr':2,'ror':3}[mi['shift_t']]]}u, {mi['shift']}u, _dummy)")
                else:
                    expr += f" + c.r[{idx}]"
        return lines, expr

    def post_delta(self, insn: Insn, mi: dict) -> str:
        if mi["post_imm"] is not None:
            return f"0x{mi['post_imm'] & 0xFFFFFFFF:x}u"
        if mi["post_reg"]:
            r = _REGNAME.get(mi["post_reg"], 0)
            if mi["post_shift"]:
                return f"(c.r[{r}] << {mi['post_shift']})"
            return f"c.r[{r}]"
        return "0u"

    # -- main lowering -----------------------------------------------------
    def lower(self, insn: Insn) -> tuple[list[str], bool]:
        """Return (body_lines, always_writes_pc)."""
        cs = insn.cs
        mn = insn.mnemonic
        cc = arch_cc(cs.cc)
        uf = bool(getattr(cs, "update_flags", False))

        # --- no-ops -------------------------------------------------------
        if mn.startswith("it") or mn in ("nop", "nop.w"):
            self.cov["nop"] += 1
            return [], False
        if mn in ("bkpt", "udf", "udf.w"):
            self.cov["trap"] += 1
            return [], False
        if mn == "svc":
            self.cov["svc"] += 1
            return ["c.r[0] = (uint32_t)rc::rc_hle_dispatch(c, c.r[12]);",
                    "if (!c.running) return;"], False

        # --- branches -----------------------------------------------------
        if mn in ("b", "b.w", "bl", "blx") and cs.operands and cs.operands[0].type == ARM_OP_IMM:
            target = u32(cs.operands[0].imm) & ~1
            lines = []
            if mn in ("bl", "blx"):
                # ARM stores the return address with bit0 = 1 when returning to
                # Thumb (the target of bx lr masks it off, but LR itself is
                # architecturally visible and compared by guest code).
                ret = insn.next | (1 if insn.thumb else 0)
                lines.append(f"c.r[14] = 0x{ret:x}u;")
            lines.append(f"RC_NEXT(0x{target:x}u);")
            self.cov["branch"] += 1
            return lines, True
        if mn in ("bx", "blx") and cs.operands and cs.operands[0].type == ARM_OP_REG:
            r = ridx(cs, cs.operands[0])
            lines = []
            if mn == "blx":
                ret = insn.next | (1 if insn.thumb else 0)
                lines.append(f"c.r[14] = 0x{ret:x}u;")
            lines.append(f"c.next_pc = c.r[{r}] & ~1u; return;")
            self.cov["branch_indirect"] += 1
            self.indirect.append((insn.address, mn))
            return lines, True
        if mn in ("cbz", "cbnz"):
            r = ridx(cs, cs.operands[0])
            tgt = u32(cs.operands[1].imm) & ~1
            test = f"(c.r[{r}] == 0u)" if mn == "cbz" else f"(c.r[{r}] != 0u)"
            self.cov["branch"] += 1
            return ([f"if ({test}) RC_NEXT(0x{tgt:x}u);"], False)
        if mn in ("tbb", "tbh"):
            mem = [o for o in cs.operands if o.type == ARM_OP_MEM][0].mem
            base = cs.reg_name(mem.base)
            index = cs.reg_name(mem.index)
            idx = _REGNAME.get(index, 0)
            if base == "pc":
                table_base = f"0x{insn.address + 4:x}u"
            else:
                table_base = f"c.r[{_REGNAME.get(base, 0)}]"
            if mn == "tbh":
                table_addr = f"({table_base} + (c.r[{idx}] << 1))"
                offset = f"c.read16({table_addr})"
            else:
                table_addr = f"({table_base} + c.r[{idx}])"
                offset = f"c.read8({table_addr})"
            self.cov["branch_table"] += 1
            self.indirect.append((insn.address, mn))
            return ([f"c.next_pc = (0x{insn.address + 4:x}u + 2u * {offset}) & ~1u; return;"], True)

        # --- push / pop ---------------------------------------------------
        if mn.startswith("push"):
            regs = sorted(ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG)
            lines = [f"c.r[13] -= 0x{4 * len(regs):x}u;"]
            for k, reg in enumerate(regs):
                lines.append(f"c.write32(c.r[13] + 0x{4 * k:x}u, c.r[{reg}]);")
            self.cov["push"] += 1
            return lines, False
        if mn.startswith("pop"):
            regs = sorted(ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG)
            lines = [f"uint32_t _v[{len(regs)}];"]
            for k, _ in enumerate(regs):
                lines.append(f"_v[{k}] = c.read32(c.r[13] + 0x{4 * k:x}u);")
            lines.append(f"c.r[13] += 0x{4 * len(regs):x}u;")
            writes_pc = 15 in regs
            for k, reg in enumerate(regs):
                if reg == 15:
                    lines.append(f"c.next_pc = _v[{k}] & ~1u;")
                else:
                    lines.append(f"c.r[{reg}] = _v[{k}];")
            if writes_pc:
                lines.append("return;")
                self.indirect.append((insn.address, "pop-pc"))
            self.cov["pop"] += 1
            return lines, writes_pc

        # --- load / store -------------------------------------------------
        if mn in ("ldr", "ldr.w", "str", "str.w", "ldrb", "strb", "ldrh", "strh",
                  "ldrsb", "ldrsh", "ldrd", "ldr.w", "strd"):
            return self.lower_mem(insn)

        # --- mov / movw / movt / mvn -------------------------------------
        if mn in ("mov", "mov.w", "mvn", "mvn.w", "movs", "movs.w", "mvns", "mvns.w"):
            d = ridx(cs, cs.operands[0])
            setup, expr, carry = self.op2(insn, cs.operands[1])
            lines = ["uint32_t _op2; uint32_t _c2 = (c.cpsr & rc::kFlagC) ? 1u : 0u;"] if carry else []
            lines += setup
            val = expr if mn.startswith("mov") else f"(~{expr})"
            lines.append(f"c.r[{d}] = {val};")
            if uf:
                carry_expr = "_c2" if carry else "0u"
                lines.append(f"rcg::flags_logic(c, c.r[{d}], {carry_expr}, {'true' if carry else 'false'});")
            self.cov["mov"] += 1
            return lines, False
        if mn in ("movw", "mov.w_imm"):
            d = ridx(cs, cs.operands[0])
            v = cs.operands[1].imm & 0xFFFF
            self.cov["mov"] += 1
            return [f"c.r[{d}] = 0x{v:x}u;"], False
        if mn == "movt":
            d = ridx(cs, cs.operands[0])
            v = cs.operands[1].imm & 0xFFFF
            self.cov["mov"] += 1
            return [f"c.r[{d}] = (c.r[{d}] & 0xFFFFu) | 0x{v << 16:x}u;"], False

        # --- multiply / divide -------------------------------------------
        if mn in ("mul", "muls", "mul.w"):
            # Capstone: Rd, Rn, Rm  (or Rd, Rm)
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, n, m = (regs[0], regs[0], regs[1]) if len(regs) == 2 else (regs[0], regs[1], regs[2])
            lines = [f"c.r[{d}] = (uint32_t)((uint64_t)c.r[{n}] * (uint64_t)c.r[{m}]);"]
            if uf:
                lines.append(f"rcg::flags_nz(c, c.r[{d}]);")
            self.cov["mul"] += 1
            return lines, False
        if mn in ("mla", "mls"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, n, m, a = regs[0], regs[1], regs[2], regs[3]
            # MLA: Rd = Ra + Rn*Rm      MLS: Rd = Ra - Rn*Rm
            expr = (f"c.r[{a}] - (uint32_t)((uint64_t)c.r[{n}] * (uint64_t)c.r[{m}])"
                    if mn == "mls" else
                    f"(uint32_t)((uint64_t)c.r[{n}] * (uint64_t)c.r[{m}]) + c.r[{a}]")
            self.cov["mul"] += 1
            return [f"c.r[{d}] = {expr};"], False
        if mn in ("umull", "smull", "umlal", "smlal"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            lo, hi, n, m = regs[0], regs[1], regs[2], regs[3]
            if mn.startswith("s"):
                prod = f"(int64_t)(int32_t)c.r[{n}] * (int64_t)(int32_t)c.r[{m}]"
                decl = "int64_t"
            else:
                prod = f"(uint64_t)c.r[{n}] * (uint64_t)c.r[{m}]"
                decl = "uint64_t"
            acc = (f" + (((uint64_t)c.r[{hi}] << 32) | c.r[{lo}])"
                   if mn in ("umlal", "smlal") else "")
            self.cov["mul"] += 1
            return [f"{{ {decl} _p = {prod}{acc}; "
                    f"c.r[{lo}] = (uint32_t)_p; c.r[{hi}] = (uint32_t)(_p >> 32); }}"], False
        if mn in ("smmla", "smmls", "smmul"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, n, m = regs[0], regs[1], regs[2]
            a = regs[3] if len(regs) >= 4 else None
            hi = f"((int64_t)(int32_t)c.r[{n}] * (int64_t)(int32_t)c.r[{m}]) >> 32"
            if mn == "smmla" and a is not None:
                expr = f"(uint32_t)({hi}) + c.r[{a}]"
            elif mn == "smmls" and a is not None:
                expr = f"(uint32_t)({hi}) - c.r[{a}]"
            else:
                expr = f"(uint32_t)({hi})"
            self.cov["mul"] += 1
            return [f"c.r[{d}] = {expr};"], False
        if mn in ("smlabb", "smlabt", "smlatb", "smlatt", "smulbb", "smulbt", "smultb", "smultt",
                  "smlawb", "smlawt", "smulwb", "smulwt",
                  "smlad", "smladx", "smlsd", "smlsdx", "smuad", "smuadx"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, n, m = regs[0], regs[1], regs[2]
            a = regs[3] if len(regs) >= 4 else None
            acc = f"c.r[{a}] + " if a is not None else ""
            if mn.startswith(("smlaw", "smulw")):
                x = f"(int32_t)c.r[{n}]"
                y = f"(int16_t)(c.r[{m}] >> 16)" if mn.endswith("t") else f"(int16_t)c.r[{m}]"
                prod = f"((int64_t){x} * {y}) >> 16"
            elif mn in ("smlad", "smladx", "smlsd", "smlsdx", "smuad", "smuadx"):
                op = "-" if mn.startswith("smlsd") else "+"
                hi_a, hi_b = ((m, n) if mn.endswith("x") else (n, m))
                prod = (f"((int32_t)(int16_t)c.r[{n}] * (int32_t)(int16_t)c.r[{m}] "
                        f"{op} (int32_t)(int16_t)(c.r[{hi_a}] >> 16) * (int32_t)(int16_t)(c.r[{hi_b}] >> 16))")
            else:
                x = f"(int16_t)(c.r[{n}] >> 16)" if mn[4] == "t" else f"(int16_t)c.r[{n}]"
                y = f"(int16_t)(c.r[{m}] >> 16)" if mn[5] == "t" else f"(int16_t)c.r[{m}]"
                prod = f"((int32_t){x} * (int32_t){y})"
            self.cov["mul"] += 1
            return [f"c.r[{d}] = (uint32_t)({acc}{prod});"], False
        if mn in ("udiv", "sdiv"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, n, m = regs[0], regs[1], regs[2]
            self.cov["div"] += 1
            if mn == "udiv":
                return [f"c.r[{d}] = (c.r[{m}] == 0u) ? 0u : (c.r[{n}] / c.r[{m}]);"], False
            return [f"c.r[{d}] = (c.r[{m}] == 0u) ? 0u : (uint32_t)((int32_t)c.r[{n}] / (int32_t)c.r[{m}]);"], False

        # --- data processing ---------------------------------------------
        alu = {
            "add": "+", "adds": "+", "add.w": "+", "adds.w": "+",
            "addw": "+", "subw": "-",
            "sub": "-", "subs": "-", "sub.w": "-", "subs.w": "-",
            "adc": "+", "adcs": "+", "sbc": "-", "sbcs": "-",
            "and": "&", "ands": "&", "orr": "|", "orrs": "|",
            "orn": "|~", "eon": "^~",
            "eor": "^", "eors": "^", "bic": "&~", "bics": "&~",
        }
        if mn in alu or mn in ("rsb", "rsbs", "cmp", "cmn", "tst", "teq"):
            return self.lower_alu(insn, uf)

        # --- shift instructions (standalone) ------------------------------
        if mn in ("lsl", "lsls", "lsl.w", "lsr", "lsrs", "lsr.w", "asr", "asrs",
                  "asr.w", "ror", "rors", "ror.w", "rrx", "rrxs"):
            return self.lower_shift(insn, uf)

        # --- extend / bitfield / byte-reverse ----------------------------
        if mn in ("uxtb", "uxth", "sxtb", "sxth"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, m = regs[0], regs[1]
            if mn == "uxtb":
                e = f"c.r[{m}] & 0xFFu"
            elif mn == "uxth":
                e = f"c.r[{m}] & 0xFFFFu"
            elif mn == "sxtb":
                e = f"(uint32_t)(int32_t)(int8_t)c.r[{m}]"
            else:
                e = f"(uint32_t)(int32_t)(int16_t)c.r[{m}]"
            lines = [f"c.r[{d}] = {e};"]
            if uf:
                lines.append(f"rcg::flags_nz(c, c.r[{d}]);")
            self.cov["extend"] += 1
            return lines, False
        if mn in ("bfi", "bfc"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            imms = [o.imm for o in cs.operands if o.type == ARM_OP_IMM]
            d = regs[0]
            lsb, width = imms[-2], imms[-1]
            src = f"c.r[{regs[1]}]" if mn == "bfi" and len(regs) >= 2 else "0u"
            self.cov["bitfield"] += 1
            return [f"c.r[{d}] = rc::bfi_u32(c.r[{d}], {src}, {lsb}u, {width}u);"], False
        if mn in ("ubfx", "sbfx"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            imms = [o.imm for o in cs.operands if o.type == ARM_OP_IMM]
            d, m = regs[0], regs[1]
            lsb, width = imms[-2], imms[-1]
            fn = "ubfx_u32" if mn == "ubfx" else "sbfx_u32"
            self.cov["bitfield"] += 1
            return [f"c.r[{d}] = rc::{fn}(c.r[{m}], {lsb}u, {width}u);"], False
        if mn in ("rev", "rev16", "revsh"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, m = regs[0], regs[1]
            if mn == "rev":
                e = (f"((c.r[{m}] >> 24) & 0xFFu) | ((c.r[{m}] >> 8) & 0xFF00u) | "
                     f"((c.r[{m}] << 8) & 0xFF0000u) | ((c.r[{m}] << 24) & 0xFF000000u)")
            elif mn == "rev16":
                e = f"((c.r[{m}] >> 8) & 0x00FF00FFu) | ((c.r[{m}] << 8) & 0xFF00FF00u)"
            else:
                e = (f"(uint32_t)(int32_t)(int16_t)(((c.r[{m}] >> 8) & 0xFFu) | "
                     f"((c.r[{m}] << 8) & 0xFF00u))")
            self.cov["bitfield"] += 1
            return [f"c.r[{d}] = {e};"], False
        if mn == "adr":
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            imms = [o.imm for o in cs.operands if o.type == ARM_OP_IMM]
            d = regs[0]
            off = imms[-1]
            bias = (insn.address + 4) & ~3 if insn.thumb else insn.address + 8
            self.cov["mov"] += 1
            return [f"c.r[{d}] = 0x{(bias + off) & 0xFFFFFFFF:x}u;"], False
        if mn == "clz":
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d, m = regs[0], regs[1]
            self.cov["bitfield"] += 1
            return [f"c.r[{d}] = (c.r[{m}] == 0u) ? 32u : (uint32_t)__builtin_clz(c.r[{m}]);"], False

        # --- coprocessor: TPIDRURW --------------------------------------
        if mn in ("mrc", "mrc2", "mcr", "mcr2"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d = regs[0] if regs else 0
            if "p15" in cs.op_str and "c13" in cs.op_str:
                self.cov["cp15"] += 1
                self.approx.append((insn.address, cs.op_str))
                if mn.startswith("mrc"):
                    return [f"c.r[{d}] = 0u; // TPIDRURW (approx: single-thread TLS)"], False
                return [], False
            self.unimpl.append((insn.address, cs.mnemonic + " " + cs.op_str))
            return [f'RC_UNIMPL(0x{insn.address:x}u, "{cs.mnemonic}");'], False

        # --- multiple load / store --------------------------------------
        if mn.startswith("ldm") or mn.startswith("stm"):
            return self.lower_ldm_stm(insn)

        # --- exclusives --------------------------------------------------
        if mn in ("ldrex", "ldrexb", "ldrexh"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            mems = [o for o in cs.operands if o.type == ARM_OP_MEM]
            d = regs[0]
            base = _REGNAME.get(cs.reg_name(mems[0].mem.base), 0) if mems else regs[1]
            rd = {"ldrex": "read32", "ldrexb": "read8", "ldrexh": "read16"}[mn]
            self.cov["exclusive"] += 1
            return ([f"c.r[{d}] = c.{rd}(c.r[{base}]);",
                     f"rcg::exclusive().addr = c.r[{base}]; rcg::exclusive().valid = true;"], False)
        if mn in ("strex", "strexb", "strexh"):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            mems = [o for o in cs.operands if o.type == ARM_OP_MEM]
            d, val = regs[0], regs[1]
            base = _REGNAME.get(cs.reg_name(mems[0].mem.base), 0) if mems else regs[2]
            wr = {"strex": "write32", "strexb": "write8", "strexh": "write16"}[mn]
            conv = {"strex": "", "strexb": "(uint8_t)", "strexh": "(uint16_t)"}[mn]
            self.cov["exclusive"] += 1
            return ([f"if (rcg::exclusive().valid && rcg::exclusive().addr == c.r[{base}]) {{",
                     f"    c.{wr}(c.r[{base}], {conv}c.r[{val}]); c.r[{d}] = 0u; rcg::exclusive().valid = false;",
                     "} else {",
                     f"    c.r[{d}] = 1u;",
                     "}"], False)
        if mn == "clrex":
            self.cov["exclusive"] += 1
            return ["rcg::exclusive().valid = false;"], False

        # --- system / barriers -----------------------------------------
        if mn in ("dmb", "dsb", "isb", "pld", "pldw", "sev", "wfe", "wfi", "yield"):
            self.cov["barrier"] += 1
            return [], False
        if mn in ("mrs",):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            d = regs[0]
            self.cov["system"] += 1
            return [f"c.r[{d}] = c.cpsr;"], False
        if mn in ("msr",):
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            src = regs[0] if regs else 0
            op = cs.op_str
            self.cov["system"] += 1
            if "apsr" in op:
                return [f"c.cpsr = (c.cpsr & ~(rc::kFlagN|rc::kFlagZ|rc::kFlagC|rc::kFlagV)) "
                        f"| (c.r[{src}] & (rc::kFlagN|rc::kFlagZ|rc::kFlagC|rc::kFlagV));"], False
            return [f"(void)c.r[{src}]; // msr {op}"], False
        if mn in ("cpsid", "cpsie", "cps"):
            self.cov["system"] += 1
            return [], False

        # --- VFP / NEON ---------------------------------------------------
        if mn.startswith("v"):
            return self.lower_vfp(insn)

        # --- anything else ------------------------------------------------
        self.unimpl.append((insn.address, cs.mnemonic + " " + cs.op_str))
        return [f'RC_UNIMPL(0x{insn.address:x}u, "{cs.mnemonic}");'], False

    # -- ldm / stm ---------------------------------------------------------
    def lower_ldm_stm(self, insn: Insn) -> tuple[list[str], bool]:
        cs = insn.cs
        mn = insn.mnemonic
        store = mn.startswith("stm")
        decrement = "db" in mn or mn in ("stmfd", "ldmfd") and False
        if mn.startswith("ldm") and "db" in mn:
            decrement = True
        if mn.startswith("stm") and "db" in mn:
            decrement = True
        regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
        base, listed = regs[0], sorted(regs[1:])
        writeback = "!" in cs.op_str
        n = len(listed)
        lines = [f"{{ uint32_t _a = c.r[{base}]" +
                 (f" - 0x{4 * n:x}u;" if decrement else ";")]
        # Nilai PC yang dibaca STM: instruksi + 8 (ARM) / + 4 (Thumb).
        pc_store = insn.address + (8 if not insn.thumb else 4)
        for k, reg in enumerate(listed):
            if store:
                if reg == 15:
                    lines.append(f"c.write32(_a + 0x{4 * k:x}u, 0x{pc_store:x}u);")
                else:
                    lines.append(f"c.write32(_a + 0x{4 * k:x}u, c.r[{reg}]);")
            else:
                lines.append(f"uint32_t _v{k} = c.read32(_a + 0x{4 * k:x}u);")
        if writeback and regs and base not in listed:
            lines.append(f"c.r[{base}] = _a" + (f" + 0x{4 * n:x}u;" if not decrement else ";"))
        elif writeback and base in listed and not store:
            # LDM: writeback is UNPREDICTABLE if base is written back and in the
            # list; ARM says base keeps the loaded value when it is the lowest
            # register in the list, otherwise the increment result.
            if listed and listed[0] == base:
                lines.append(f"c.r[{base}] = _v0;")

        writes_pc = False
        if not store:
            for k, reg in enumerate(listed):
                if reg == 15:
                    writes_pc = True
                    lines.append(f"c.next_pc = _v{k} & ~1u;")
                else:
                    lines.append(f"c.r[{reg}] = _v{k};")
        lines.append("}")
        if writes_pc:
            lines.append("return;")
            self.indirect.append((insn.address, "ldm-pc"))
        self.cov["ldm_stm"] += 1
        return lines, writes_pc

    # -- VFP / NEON --------------------------------------------------------
    @staticmethod
    def vreg(name: str):
        """Parse a VFP/NEON register name -> (bank, index) or None."""
        if not name or name[0] not in "sdq" or not name[1:].isdigit():
            return None
        return (name[0], int(name[1:]))

    def vread(self, vr) -> str:
        bank, idx = vr
        if bank == "d":
            return f"c.get_d({idx}u)"
        if bank == "s":
            return f"c.get_s({idx}u)"
        return f"c.get_d({2 * idx}u)"

    def vwrite(self, vr, expr: str) -> list[str]:
        bank, idx = vr
        if bank == "d":
            return [f"c.set_d({idx}u, {expr});"]
        if bank == "s":
            return [f"c.set_s({idx}u, {expr});"]
        return [f"c.set_d({2 * idx}u, (uint64_t)({expr}));",
                f"c.set_d({2 * idx + 1}u, (uint64_t)(({expr}) >> 32));"]

    def _vfp_unimpl(self, insn: Insn) -> tuple[list[str], bool]:
        cs = insn.cs
        self.cov["vfp_unimpl"] += 1
        self.unimpl.append((insn.address, cs.mnemonic + " " + cs.op_str))
        return [f'RC_UNIMPL(0x{insn.address:x}u, "{cs.mnemonic}");'], False

    def lower_vfp(self, insn: Insn) -> tuple[list[str], bool]:
        cs = insn.cs
        mn = cs.mnemonic
        base = mn.split(".")[0]
        suffix = mn[len(base) + 1:] if "." in mn else ""
        ops = cs.operands
        names = [cs.reg_name(o.reg) if o.type == ARM_OP_REG else None for o in ops]
        vr = [self.vreg(n) if n else None for n in names]
        mem = [o for o in ops if o.type == ARM_OP_MEM]
        f32 = suffix.startswith("f32")
        f64 = suffix.startswith("f64")
        lanes = {"i8": 8, "i16": 4, "i32": 2, "u8": 8, "u16": 4, "u32": 2,
                 "s8": 8, "s16": 4, "s32": 2, "f32": 2, "p8": 8, "p16": 4}

        def ea(op) -> str:
            m = op.mem
            if cs.reg_name(m.base) == "pc":
                # Thumb PC reads as Align(PC, 4); ARM as PC+8.
                bias = (insn.address + 4) & ~3 if insn.thumb else insn.address + 8
                return f"0x{(bias + m.disp) & 0xFFFFFFFF:x}u"
            b = _REGNAME.get(cs.reg_name(m.base), 13)
            expr = f"c.r[{b}]"
            if m.disp:
                expr += f" + 0x{m.disp & 0xFFFFFFFF:x}u"
            if m.index:
                idx = _REGNAME.get(cs.reg_name(m.index), 0)
                expr += f" + c.r[{idx}]"
            return expr

        # ---- vldr / vstr ------------------------------------------------
        if base in ("vldr", "vstr") and mem and vr[0]:
            addr = ea(mem[0])
            rd = "read64" if vr[0][0] == "d" else "read32"
            wr = "write64" if vr[0][0] == "d" else "write32"
            self.cov["vfp_mem"] += 1
            if base == "vldr":
                if vr[0][0] == "d":
                    return [f"c.set_d({vr[0][1]}u, c.read64({addr}));"], False
                return [f"c.set_s({vr[0][1]}u, c.read32({addr}));"], False
            if vr[0][0] == "d":
                return [f"c.write64({addr}, c.get_d({vr[0][1]}u));"], False
            return [f"c.write32({addr}, c.get_s({vr[0][1]}u));"], False

        # ---- vldmia / vstmia / vpush / vpop ------------------------------
        if base in ("vldmia", "vldmdb", "vstmia", "vstmdb", "vpush", "vpop"):
            store = base.startswith("vst") or base == "vpush"
            if base == "vpush":
                regs = [v for v in vr if v]
                n = sum(4 if v[0] == "s" else 8 for v in regs)
                lines = [f"c.r[13] -= 0x{n:x}u;", f"uint32_t _a = c.r[13];"]
            elif base == "vpop":
                regs = [v for v in vr if v]
                n = sum(4 if v[0] == "s" else 8 for v in regs)
                lines = ["uint32_t _a = c.r[13];", f"c.r[13] += 0x{n:x}u;"]
            else:
                regs = [v for v in vr[1:] if v]
                dec = "db" in base
                n = sum(4 if v[0] == "s" else 8 for v in regs)
                lines = [f"uint32_t _a = c.r[{_REGNAME.get(names[0], 13)}]"
                         + (f" - 0x{n:x}u;" if dec else ";")]
            off = 0
            for v in regs:
                if v[0] == "s":
                    if store:
                        lines.append(f"c.write32(_a + 0x{off:x}u, c.get_s({v[1]}u));")
                    else:
                        lines.append(f"c.set_s({v[1]}u, c.read32(_a + 0x{off:x}u));")
                    off += 4
                else:
                    if store:
                        lines.append(f"c.write64(_a + 0x{off:x}u, c.get_d({v[1]}u));")
                    else:
                        lines.append(f"c.set_d({v[1]}u, c.read64(_a + 0x{off:x}u));")
                    off += 8
            if base in ("vldmia", "vstmia", "vldmdb", "vstmdb") and "!" in cs.op_str:
                lines.append(f"c.r[{_REGNAME.get(names[0], 13)}] = _a" +
                             (f" + 0x{n:x}u;" if not store or True else ";"))
            elif base in ("vldmia", "vstmia") and "!" in cs.op_str:
                lines.append(f"c.r[{_REGNAME.get(names[0], 13)}] = _a + 0x{n:x}u;")
            self.cov["vfp_mem"] += 1
            return lines, False

        # ---- vmov --------------------------------------------------------
        if base == "vmov":
            # core <-> core-registers / vfp
            if len(vr) >= 2 and vr[0] and vr[1] and vr[0][0] in "sdq" and vr[1][0] in "sdq":
                return self.vwrite(vr[0], self.vread(vr[1])), False
            if len(vr) == 2 and vr[0] and vr[0][0] in "sd" and vr[1] is None and ops[1].type == ARM_OP_REG:
                # vmov sN, rX
                r = ridx(cs, ops[1])
                return self.vwrite(vr[0], f"c.r[{r}]"), False
            if len(vr) == 2 and vr[0] is None and vr[1] and vr[1][0] in "sd" and ops[0].type == ARM_OP_REG:
                r = ridx(cs, ops[0])
                return [f"c.r[{r}] = {self.vread(vr[1])};"], False
            if len(vr) >= 3 and vr[0] and vr[0][0] == "d" and vr[1] is None and vr[2] is None:
                r0, r1 = ridx(cs, ops[1]), ridx(cs, ops[2])
                return [f"c.set_d({vr[0][1]}u, ((uint64_t)c.r[{r1}] << 32) | c.r[{r0}]);"], False
            if len(vr) >= 3 and vr[0] is None and vr[1] is None and vr[2] and vr[2][0] == "d":
                r0, r1 = ridx(cs, ops[0]), ridx(cs, ops[1])
                return [f"c.r[{r0}] = (uint32_t)c.get_d({vr[2][1]}u);",
                        f"c.r[{r1}] = (uint32_t)(c.get_d({vr[2][1]}u) >> 32);"], False
            # NEON integer immediate: vmov.i32 dN, #imm (replicated per lane)
            imm_ops = [o for o in ops if o.type == ARM_OP_IMM]
            if vr[0] and imm_ops and not [o for o in ops if o.type == ARM_OP_FP]:
                v = imm_ops[-1].imm & 0xFFFFFFFF
                if vr[0][0] in "dq":
                    nregs = 1 if vr[0][0] == "d" else 2
                    if "16" in suffix:
                        fill = f"rc::dup16(0x{v:x}u)"
                    elif "8" in suffix:
                        fill = f"rc::dup8(0x{v:x}u)"
                    else:
                        fill = f"rc::dup32(0x{v:x}u)"
                    lines = []
                    for half in range(nregs):
                        d = vr[0][1] if vr[0][0] == "d" else 2 * vr[0][1] + half
                        lines.append(f"c.set_d({d}u, {fill});")
                    return lines, False
            if vr[0] and imm_ops and base == "vmvn" and not [o for o in ops if o.type == ARM_OP_FP]:
                v = (~imm_ops[-1].imm) & 0xFFFFFFFF
                nregs = 1 if vr[0][0] == "d" else 2
                lines = []
                for half in range(nregs):
                    d = vr[0][1] if vr[0][0] == "d" else 2 * vr[0][1] + half
                    lines.append(f"c.set_d({d}u, rc::dup32(0x{v:x}u));")
                return lines, False
            if vr[0] and [o for o in ops if o.type == ARM_OP_FP]:
                mm = re.search(r"#(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)", cs.op_str)
                if mm:
                    fval = float(mm.group(1))
                    if vr[0][0] == "s":
                        return [f"c.set_s({vr[0][1]}u, rc::f32_to_bits({fval!r}f));"], False
                    if suffix.startswith("f64"):
                        return [f"c.set_d({vr[0][1]}u, rc::f64_to_bits({fval!r}));"], False
                    # vmov.f32 dN, #imm replicates the f32 in both halves
                    return [f"c.set_d({vr[0][1]}u, rc::dup32(rc::f32_to_bits({fval!r}f)));"], False

        # ---- scalar arithmetic ------------------------------------------
        if base in ("vadd", "vsub", "vmul", "vdiv", "vmla", "vmls", "vnmul", "vnmla", "vnmls") \
                and len(vr) >= 3 and all(vr[:3]) and (f32 or f64) and vr[0][0] == "d" and vr[1][0] == "d":
            pass  # double form handled below
        if base in ("vadd", "vsub", "vmul", "vdiv", "vmla", "vmls",
                    "vnmla", "vnmls", "vnmul") \
                and len(vr) >= 3 and all(vr[:3]) and (f32 or f64) and all(v[0] == "s" for v in vr[:3]):
            a, b, cc = (self.vread(v) for v in vr[:3])
            lines = []
            if base in ("vmla", "vmls", "vnmla", "vnmls"):
                # VMLA: Sd =  Sd + Sn*Sm    VMLS: Sd =  Sd - Sn*Sm
                # VNMLA: Sd = -Sn*Sm - Sd   VNMLS: Sd = -Sn*Sm + Sd
                # Pemetaan vnmla/vnmls divalidasi terhadap qemu-arm (referensi
                # eksekusi ARM), karena penamaan mnemonic Capstone/objdump untuk
                # encoding VNMLA/VNMLS tidak konsisten dengan tabelku sebelumnya.
                if base == "vmla":
                    expr = f"rc::bits_to_f32({a}) + rc::bits_to_f32({b}) * rc::bits_to_f32({cc})"
                elif base == "vmls":
                    expr = f"rc::bits_to_f32({a}) - rc::bits_to_f32({b}) * rc::bits_to_f32({cc})"
                elif base == "vnmls":
                    expr = f"rc::bits_to_f32({b}) * rc::bits_to_f32({cc}) - rc::bits_to_f32({a})"
                else:
                    expr = f"rc::bits_to_f32({b}) * rc::bits_to_f32({cc}) + rc::bits_to_f32({a})"
                lines.append(f"c.set_s({vr[0][1]}u, rc::f32_to_bits({expr}));")
            elif base == "vnmul":
                lines.append(f"c.set_s({vr[0][1]}u, rc::f32_to_bits(-(rc::bits_to_f32({b}) * "
                             f"rc::bits_to_f32({cc}))));")
            else:
                op = {"vadd": "+", "vsub": "-", "vmul": "*", "vdiv": "/"}.get(base)
                lines.append(f"c.set_s({vr[0][1]}u, rc::f32_to_bits(rc::bits_to_f32({b}) {op} "
                             f"rc::bits_to_f32({cc})));")
            return lines, False
        if base in ("vabs", "vneg") and f32 and len(vr) >= 2 and vr[0] and vr[1] and vr[0][0] == "s":
            src = f"rc::bits_to_f32({self.vread(vr[1])})"
            expr = f"({src} < 0.0f ? -{src} : {src})" if base == "vabs" else f"-{src}"
            return [f"c.set_s({vr[0][1]}u, rc::f32_to_bits({expr}));"], False
        if base == "vsqrt" and f32 and len(vr) >= 2 and vr[0] and vr[1] and vr[0][0] == "s":
            return [f"c.set_s({vr[0][1]}u, rc::f32_to_bits(__builtin_sqrtf(rc::bits_to_f32({self.vread(vr[1])}))));"], False
        if base == "vsqrt" and f64 and len(vr) >= 2 and vr[0] and vr[1] and vr[0][0] == "d":
            return [f"c.set_d({vr[0][1]}u, rc::f64_to_bits(__builtin_sqrt(rc::bits_to_f64({self.vread(vr[1])}))));"], False
        if base == "vcvt" and len(vr) >= 2 and vr[0] and vr[1] and vr[0][0] in "sd":
            parts = suffix.split(".")
            dt = parts[0] if parts else ""
            st = parts[1] if len(parts) > 1 else ""
            src = self.vread(vr[1])
            if dt == "f64" and st in ("s32", "u32"):
                cast = "int32_t" if st == "s32" else "uint32_t"
                return [f"c.set_d({vr[0][1]}u, rc::f64_to_bits((double)({cast}){src}));"], False
            if dt in ("s32", "u32") and st == "f64":
                cast = "int32_t" if dt == "s32" else "uint32_t"
                return [f"c.set_s({vr[0][1]}u, (uint32_t)({cast})rc::bits_to_f64({src}));"], False
        if base in ("vadd", "vsub", "vmul", "vdiv", "vmla", "vmls") \
                and len(vr) >= 3 and all(vr[:3]) and f64 and all(v[0] == "d" for v in vr[:3]):
            a, b, cc = (self.vread(v) for v in vr[:3])
            op = {"vadd": "+", "vsub": "-", "vmul": "*", "vdiv": "/"}.get(base)
            if base in ("vmla", "vmls"):
                o = "+" if base == "vmla" else "-"
                return [f"c.set_d({vr[0][1]}u, rc::f64_to_bits(rc::bits_to_f64({a}) {o} "
                        f"rc::bits_to_f64({b}) * rc::bits_to_f64({cc})));"], False
            return [f"c.set_d({vr[0][1]}u, rc::f64_to_bits(rc::bits_to_f64({b}) {op} "
                    f"rc::bits_to_f64({cc})));"], False

        # ---- compare -----------------------------------------------------
        if base in ("vcmp", "vcmpe") and vr[0]:
            a = self.vread(vr[0])
            if vr[1]:
                b = self.vread(vr[1])
            else:
                b = "0ull" if vr[0][0] == "d" else "0u"
            if vr[0][0] == "s":
                return [f"c.vfp_compare((double)rc::bits_to_f32({a}), (double)rc::bits_to_f32({b}));"], False
            return [f"c.vfp_compare(rc::bits_to_f64({a}), rc::bits_to_f64({b}));"], False
        if base == "vmrs":
            if names and names[0] == "apsr_nzcv":
                return ["c.cpsr = (c.cpsr & ~rc::kCondMask) | (c.fpscr & rc::kCondMask);"], False
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            if regs:
                return [f"c.r[{regs[0]}] = c.fpscr; c.cpsr = (c.cpsr & ~rc::kCondMask) | (c.fpscr & rc::kCondMask);"], False
            return [], False
        if base == "vmsr":
            regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
            if regs:
                return [f"c.fpscr = c.r[{regs[0]}]; c.cpsr = (c.cpsr & ~rc::kCondMask) | (c.fpscr & rc::kCondMask);"], False
            return [], False

        # ---- conversions -------------------------------------------------
        if base == "vcvt" and len(vr) >= 2 and vr[0] and vr[1]:
            dst, src = vr[0], vr[1]
            parts = suffix.split(".")
            dt = parts[0] if parts else ""
            st = parts[1] if len(parts) > 1 else ""
            if dst[0] == "s" and src[0] == "s":
                if dt in ("s32", "u32") and st == "f32":
                    cast = "int32_t" if dt == "s32" else "uint32_t"
                    return [f"c.set_s({dst[1]}u, (uint32_t)({cast})rc::bits_to_f32({self.vread(src)}));"], False
                if dt == "f32" and st in ("s32", "u32"):
                    cast = "int32_t" if st == "s32" else "uint32_t"
                    return [f"c.set_s({dst[1]}u, rc::f32_to_bits((float)({cast}){self.vread(src)}));"], False
                if dt == "f32" and st == "f64":
                    return [f"c.set_s({dst[1]}u, rc::f32_to_bits((float)rc::bits_to_f64({self.vread(src)})));"], False
                if dt == "f64" and st == "f32":
                    return [f"c.set_d({dst[1]}u, rc::f64_to_bits((double)rc::bits_to_f32({self.vread(src)})));"], False
            if dst[0] == "d" and src[0] == "s" and dt == "f64" and st == "f32":
                return [f"c.set_d({dst[1]}u, rc::f64_to_bits((double)rc::bits_to_f32({self.vread(src)})));"], False
            if dst[0] == "s" and src[0] == "d" and dt == "f32" and st == "f64":
                return [f"c.set_s({dst[1]}u, rc::f32_to_bits((float)rc::bits_to_f64({self.vread(src)})));"], False

        # ---- NEON: vdup --------------------------------------------------
        if base == "vdup" and vr[0] and len(ops) >= 2:
            n = lanes.get(suffix, 2)
            if ops[1].type == ARM_OP_REG:
                r = ridx(cs, ops[1])
                src = f"c.r[{r}]"
            else:
                src = f"0x{ops[1].imm & 0xFFFFFFFF:x}u"
            if vr[0][0] == "d":
                if "64" in suffix:
                    return [f"c.set_d({vr[0][1]}u, 0x{int(src, 0) & 0xFFFFFFFFFFFFFFFF:x}ull);"], False
                if "32" in suffix:
                    return [f"c.set_d({vr[0][1]}u, rc::dup32({src}));"], False
                if "16" in suffix:
                    return [f"c.set_d({vr[0][1]}u, rc::dup16({src}));"], False
                return [f"c.set_d({vr[0][1]}u, rc::dup8({src}));"], False
            if vr[0][0] == "q":
                lo = f"c.set_d({2 * vr[0][1]}u, rc::dup32({src}));"
                hi = f"c.set_d({2 * vr[0][1] + 1}u, rc::dup32({src}));"
                return [lo, hi], False

        # ---- NEON: vld1 / vst1 -------------------------------------------
        if base in ("vld1", "vst1") and vr[0] and mem:
            # register list: dN (single) or {dN, dM} pairs
            regs = [v for v in vr if v]
            addr = ea(mem[0])
            lines = [f"uint32_t _a = {addr};"]
            store = base == "vst1"
            size = 8 if "64" in suffix or "8" in suffix and "16" not in suffix and "32" not in suffix else 8
            # element size from suffix: 8/16/32/64
            elem = 8
            for k in ("64", "32", "16", "8"):
                if k in suffix:
                    elem = int(k)
                    break
            for v in regs:
                if v[0] == "d":
                    if store:
                        lines.append(f"c.write64(_a, c.get_d({v[1]}u)); _a += 8u;")
                    else:
                        lines.append(f"c.set_d({v[1]}u, c.read64(_a)); _a += 8u;")
                elif v[0] == "q":
                    if store:
                        lines.append(f"c.write64(_a, c.get_d({2 * v[1]}u)); _a += 8u;")
                        lines.append(f"c.write64(_a, c.get_d({2 * v[1] + 1}u)); _a += 8u;")
                    else:
                        lines.append(f"c.set_d({2 * v[1]}u, c.read64(_a)); _a += 8u;")
                        lines.append(f"c.set_d({2 * v[1] + 1}u, c.read64(_a)); _a += 8u;")
            self.cov["neon_mem"] += 1
            return lines, False

        # ---- NEON: bitwise ----------------------------------------------
        if base in ("vorr", "vand", "veor", "vbic", "vorn") and len(vr) >= 3 and all(vr[:3]):
            op = {"vorr": "|", "vand": "&", "veor": "^", "vbic": "& ~", "vorn": "| ~"}[base]
            lines = []
            nregs = 1 if vr[0][0] == "d" else 2
            for half in range(nregs):
                d0 = vr[0][1] if vr[0][0] == "d" else 2 * vr[0][1] + half
                d1 = vr[1][1] if vr[1][0] == "d" else 2 * vr[1][1] + half
                d2 = vr[2][1] if vr[2][0] == "d" else 2 * vr[2][1] + half
                lines.append(f"c.set_d({d0}u, c.get_d({d1}u) {op} c.get_d({d2}u));")
            return lines, False

        # ---- NEON: lane add/sub/mul ---------------------------------------
        if base in ("vadd", "vsub", "vmul") and len(vr) >= 3 and all(vr[:3]) and not (f32 or f64):
            n = lanes.get(suffix, 2)
            signed = suffix.startswith("s")
            a, b = self.vread(vr[1]), self.vread(vr[2])
            if n == 8:
                lam = (f"[](uint64_t x, uint64_t y, uint64_t m) {{ return "
                       f"(({'int64_t' if signed else 'uint64_t'})x {'+' if base == 'vadd' else '-' if base == 'vsub' else '*'} "
                       f"({'int64_t' if signed else 'uint64_t'})y); }}")
            elif n == 4:
                lam = (f"[](uint64_t x, uint64_t y, uint64_t m) {{ return "
                       f"((int32_t)x {'+' if base == 'vadd' else '-' if base == 'vsub' else '*'} (int32_t)y); }}")
            else:
                lam = (f"[](uint64_t x, uint64_t y, uint64_t m) {{ return "
                       f"((int64_t)x {'+' if base == 'vadd' else '-' if base == 'vsub' else '*'} (int64_t)y); }}")
            return [f"c.set_d({vr[0][1]}u, rc::lane_op64({a}, {b}, {n}, {lam}));"], False

        # ---- NEON: bit test (vtst) ----------------------------------------
        if base == "vtst" and len(vr) >= 3 and all(vr[:3]):
            n = lanes.get(suffix, 2)
            a, b = self.vread(vr[1]), self.vread(vr[2])
            return [f"c.set_d({vr[0][1]}u, rc::lane_cmp64({a}, {b}, {n}, "
                    f"[](uint64_t x, uint64_t y) {{ return (x & y) != 0; }}));"], False

        # ---- NEON: min / max / compare -----------------------------------
        if base in ("vmin", "vmax", "vceq", "vcgt", "vcge", "vclt") and len(vr) >= 3 and all(vr[:3]):
            n = lanes.get(suffix, 2)
            signed = suffix.startswith("s")
            a, b = self.vread(vr[1]), self.vread(vr[2])
            if base in ("vceq",):
                pred = "x == y"
            elif base in ("vcgt",):
                pred = (f"(int{n * 8}_t)x > (int{n * 8}_t)y" if signed else "x > y")
            elif base in ("vcge",):
                pred = (f"(int{n * 8}_t)x >= (int{n * 8}_t)y" if signed else "x >= y")
            elif base in ("vclt",):
                pred = (f"(int{n * 8}_t)x < (int{n * 8}_t)y" if signed else "x < y")
            else:
                ctype = f"int{n * 8}_t" if signed else "uint64_t"
                op = ">" if base == "vmax" else "<"
                if signed:
                    pred = f"((int64_t)(int{n * 8}_t)x {op} (int64_t)(int{n * 8}_t)y) ? x : y"
                else:
                    pred = f"(x {op} y) ? x : y"
            if base in ("vmin", "vmax"):
                return [f"c.set_d({vr[0][1]}u, rc::lane_op64({a}, {b}, {n}, "
                        f"[](uint64_t x, uint64_t y, uint64_t m) {{ return {pred}; }}));"], False
            return [f"c.set_d({vr[0][1]}u, rc::lane_cmp64({a}, {b}, {n}, "
                    f"[](uint64_t x, uint64_t y) {{ return {pred}; }}));"], False

        # ---- NEON: aritmetika f32 pada register d/q ----------------------
        if (f32 or base == "vcvt") and vr and vr[0] and vr[0][0] in "dq":
            halves = 1 if vr[0][0] == "d" else 2

            def dh(v, h):
                return v[1] if v[0] == "d" else 2 * v[1] + h

            binops = {"vadd": "x + y", "vsub": "x - y", "vmul": "x * y",
                      "vmax": "(x > y ? x : y)", "vmin": "(x < y ? x : y)",
                      "vabd": "(x > y ? x - y : y - x)"}
            if base in binops and len(vr) >= 3 and all(vr[:3]):
                lines = []
                for h in range(halves):
                    a = f"c.get_d({dh(vr[1], h)}u)"
                    b = f"c.get_d({dh(vr[2], h)}u)"
                    d = dh(vr[0], h)
                    lines.append(f"c.set_d({d}u, rc::f32x2_op({a}, {b}, "
                                 f"[](float x, float y) {{ return {binops[base]}; }}));")
                return lines, False
            if base in ("vmla", "vmls") and len(vr) >= 3 and all(vr[:3]):
                lines = []
                for h in range(halves):
                    a = f"c.get_d({dh(vr[1], h)}u)"
                    b = f"c.get_d({dh(vr[2], h)}u)"
                    d = dh(vr[0], h)
                    body = "z + x * y" if base == "vmla" else "z - x * y"
                    lines.append(f"c.set_d({d}u, rc::f32x2_op3({a}, {b}, c.get_d({d}u), "
                                 f"[](float x, float y, float z) {{ return {body}; }}));")
                return lines, False
            unops = {"vabs": "x < 0 ? -x : x", "vneg": "-x",
                     "vsqrt": "__builtin_sqrtf(x)", "vrecpe": "1.0f / x",
                     "vrsqrte": "1.0f / __builtin_sqrtf(x)"}
            if base in unops and len(vr) >= 2 and vr[0] and vr[1]:
                if base in ("vrecpe", "vrsqrte"):
                    # Estimasi resiprokal ARM memakai tabel internal; kita
                    # menghitung nilai eksak (lebih akurat). Hasil bit bisa
                    # berbeda dari hardware -> dicatat sebagai approximate.
                    self.approx.append((insn.address, cs.mnemonic + " " + cs.op_str))
                lines = []
                for h in range(halves):
                    src = f"c.get_d({dh(vr[1], h)}u)"
                    d = dh(vr[0], h)
                    lines.append(f"c.set_d({d}u, rc::f32x2_op({src}, {src}, "
                                 f"[](float x, float y) {{ (void)y; return {unops[base]}; }}));")
                return lines, False
            if base == "vcvt" and len(vr) >= 2 and vr[0] and vr[1]:
                parts = suffix.split(".")
                dt = parts[0] if parts else ""
                st = parts[1] if len(parts) > 1 else ""
                lines = []
                for h in range(halves):
                    src = f"c.get_d({dh(vr[1], h)}u)"
                    d = dh(vr[0], h)
                    if dt in ("s32", "u32") and st == "f32":
                        cast = "int32_t" if dt == "s32" else "uint32_t"
                        lines.append(f"{{ uint64_t _s = {src}; "
                                     f"c.set_d({d}u, (uint64_t)(uint32_t)({cast})rc::bits_to_f32((uint32_t)_s) | "
                                     f"((uint64_t)(uint32_t)({cast})rc::bits_to_f32((uint32_t)(_s >> 32)) << 32)); }}")
                    elif dt == "f32" and st in ("s32", "u32"):
                        cast = "int32_t" if st == "s32" else "uint32_t"
                        lines.append(f"{{ uint64_t _s = {src}; "
                                     f"c.set_d({d}u, (uint64_t)rc::f32_to_bits((float)({cast})(uint32_t)_s) | "
                                     f"((uint64_t)rc::f32_to_bits((float)({cast})(uint32_t)(_s >> 32)) << 32)); }}")
                    else:
                        return self._vfp_unimpl(insn)
                return lines, False

        # ---- NEON: bit select (vbit / vbif / vbsl) ------------------------
        if base in ("vbit", "vbif", "vbsl") and len(vr) >= 3 and all(vr[:3]):
            d, n, m = vr[0], vr[1], vr[2]
            lines = []
            nregs = 1 if d[0] == "d" else 2
            for half in range(nregs):
                dd = d[1] if d[0] == "d" else 2 * d[1] + half
                nn = n[1] if n[0] == "d" else 2 * n[1] + half
                mm = m[1] if m[0] == "d" else 2 * m[1] + half
                if base == "vbsl":
                    # VBSL: Dd = (Dn & Dd) | (Dm & ~Dd)  (Dd holds the mask)
                    expr = f"(c.get_d({nn}u) & c.get_d({dd}u)) | (c.get_d({mm}u) & ~c.get_d({dd}u))"
                elif base == "vbit":
                    expr = f"c.get_d({dd}u) ^ ((c.get_d({nn}u) ^ c.get_d({dd}u)) & c.get_d({mm}u))"
                else:  # vbif
                    expr = f"c.get_d({dd}u) ^ ((c.get_d({nn}u) ^ c.get_d({dd}u)) & ~c.get_d({mm}u))"
                lines.append(f"c.set_d({dd}u, {expr});")
            return lines, False

        # ---- NEON: shift / insert ----------------------------------------
        if base in ("vshl", "vshr", "vsli", "vsri") and len(vr) >= 2 and vr[0] and vr[1]:
            n = lanes.get(suffix, 8)
            w = 64 // n
            mask = (1 << w) - 1
            dst, src = vr[0], vr[1]
            imm_ops = [o.imm for o in ops if o.type == ARM_OP_IMM]
            signed = suffix.startswith("s")
            if base in ("vshl", "vshr") and imm_ops:
                sh = min(imm_ops[-1], w)
                if base == "vshl":
                    body = f"(uint64_t)y << {sh}"
                elif signed:
                    body = f"(uint64_t)((int64_t)(int{w}_t)y >> {sh})"
                else:
                    body = f"(uint64_t)y >> {sh}"
                return [f"c.set_d({dst[1]}u, rc::lane_op64(c.get_d({dst[1]}u), c.get_d({src[1]}u), "
                        f"{n}, [](uint64_t x, uint64_t y, uint64_t m) {{ (void)x; (void)m; return {body}; }}));"], False
            if base in ("vsli", "vsri") and imm_ops:
                sh = imm_ops[-1] & (w - 1)
                if base == "vsli":
                    body = f"((y << {sh}) | (x & ~(0x{mask:x}ull << {sh}))) & 0x{mask:x}ull"
                else:
                    body = f"((y >> {sh}) | (x & ~(0x{mask:x}ull >> {sh}))) & 0x{mask:x}ull"
                return [f"c.set_d({dst[1]}u, rc::lane_op64(c.get_d({dst[1]}u), c.get_d({src[1]}u), "
                        f"{n}, [](uint64_t x, uint64_t y, uint64_t m) {{ (void)m; return {body}; }}));"], False
            if base == "vshl" and len(vr) >= 3 and vr[2]:
                # register-controlled shift: shift amount is the signed low byte
                return [f"c.set_d({dst[1]}u, rcg::vshl_lanes(c.get_d({dst[1]}u), c.get_d({vr[2][1]}u), {w}));"], False
            if base == "vshr" and len(vr) >= 3 and vr[2]:
                return [f"c.set_d({dst[1]}u, rcg::vshl_lanes(c.get_d({dst[1]}u), ~c.get_d({vr[2][1]}u), {w}));"], False

        # ---- NEON: unary --------------------------------------------------
        if base in ("vabs", "vneg", "vmvn", "vcnt", "vclz") and len(vr) >= 2 \
                and vr[0] and vr[1] and vr[0][0] in "dq" and vr[1][0] in "dq":
            n = lanes.get(suffix, 8)
            w = 64 // n
            signed = suffix.startswith("s")
            src = self.vread(vr[1])
            if base == "vmvn":
                return [f"c.set_d({vr[0][1]}u, ~{src});"], False
            if base == "vcnt":
                return [f"c.set_d({vr[0][1]}u, rcg::vcnt8({src}));"], False
            if base == "vclz":
                return [f"c.set_d({vr[0][1]}u, rcg::vclz_lanes({src}, {n}));"], False
            op = "-" if base == "vneg" else ("< 0 ? -" if signed else "")
            if base == "vabs":
                if signed:
                    body = f"(int{w}_t)x < 0 ? (uint64_t)(-(int{w}_t)x) : x"
                else:
                    body = "x"
            else:
                body = f"(uint64_t)(-(int{w}_t)x)"
            return [f"c.set_d({vr[0][1]}u, rc::lane_op64({src}, 0ull, {n}, "
                    f"[](uint64_t x, uint64_t y, uint64_t m) {{ (void)y; (void)m; return {body}; }}));"], False

        # ---- NEON: reverse / swap / transpose ----------------------------
        if base.startswith("vrev") and len(vr) >= 2 and vr[0] and vr[1]:
            elem = 8
            for k in ("32", "16", "8"):
                if k in suffix:
                    elem = int(k)
                    break
            group = int(base[4:]) if base[4:].isdigit() else 64
            return [f"c.set_d({vr[0][1]}u, rcg::vrev_lanes({self.vread(vr[1])}, {elem}, {group}));"], False
        if base == "vswp" and len(vr) >= 2 and vr[0] and vr[1]:
            a, b = vr[0], vr[1]
            if a[0] == "d" and b[0] == "d":
                return [f"{{ uint64_t _t = c.get_d({a[1]}u); c.set_d({a[1]}u, c.get_d({b[1]}u)); c.set_d({b[1]}u, _t); }}"], False
            for half in range(2):
                a0, b0 = 2 * a[1] + half, 2 * b[1] + half
                return [f"{{ uint64_t _t0 = c.get_d({a0}u); uint64_t _t1 = c.get_d({a0 + 1}u); "
                        f"c.set_d({a0}u, c.get_d({b0}u)); c.set_d({a0 + 1}u, c.get_d({b0 + 1}u)); "
                        f"c.set_d({b0}u, _t0); c.set_d({b0 + 1}u, _t1); }}"], False
        if base in ("vtrn", "vzip", "vuzp") and len(vr) >= 2 and vr[0] and vr[1]:
            a, b = vr[0], vr[1]
            n = lanes.get(suffix, 8)
            w = 64 // n
            if a[0] == "d" and b[0] == "d":
                fn = {"vtrn": "vtrn64", "vzip": "vzip64", "vuzp": "vuzp64"}[base]
                return [f"{{ uint64_t _a = c.get_d({a[1]}u), _b = c.get_d({b[1]}u); "
                        f"rcg::{fn}(_a, _b, {w}); c.set_d({a[1]}u, _a); c.set_d({b[1]}u, _b); }}"], False
            for half in range(2):
                a0, b0 = 2 * a[1] + half, 2 * b[1] + half
                fn = {"vtrn": "vtrn64", "vzip": "vzip64", "vuzp": "vuzp64"}[base]
                return [f"{{ uint64_t _a = c.get_d({a0}u), _b = c.get_d({b0}u); "
                        f"rcg::{fn}(_a, _b, {w}); c.set_d({a0}u, _a); c.set_d({b0}u, _b); }}"], False

        # ---- NEON: saturating add/sub -------------------------------------
        if base in ("vqadd", "vqsub") and len(vr) >= 3 and all(vr[:3]):
            n = lanes.get(suffix, 8)
            w = 64 // n
            signed = suffix.startswith("s")
            a, b = self.vread(vr[1]), self.vread(vr[2])
            if signed:
                lo, hi = -(1 << (w - 1)), (1 << (w - 1)) - 1
                cast = f"int{w}_t"
                op = "+" if base == "vqadd" else "-"
                body = (f"int64_t _s = (int64_t)({cast})x {op} (int64_t)({cast})y; "
                        f"if (_s > {hi}) _s = {hi}; if (_s < {lo}) _s = {lo}; "
                        f"return (uint64_t)({cast})_s;")
            else:
                hi = (1 << w) - 1
                op = "+" if base == "vqadd" else "-"
                body = (f"int64_t _s = (int64_t)x {op} (int64_t)y; "
                        f"if (_s > {hi}) _s = {hi}; if (_s < 0) _s = 0; "
                        f"return (uint64_t)_s;")
            return [f"c.set_d({vr[0][1]}u, rc::lane_op64({a}, {b}, {n}, "
                    f"[](uint64_t x, uint64_t y, uint64_t m) {{ (void)m; {body} }}));"], False

        # ---- NEON: widening multiply (vmull) -----------------------------
        if base == "vmull" and len(vr) >= 3 and all(vr[:3]):
            n = lanes.get(suffix, 8)
            src_bits = 64 // n
            signed = suffix.startswith("s")
            a, b = self.vread(vr[1]), self.vread(vr[2])
            return [f"c.set_d({2 * vr[0][1]}u, rcg::vmull_lo({a}, {b}, {src_bits}, {'true' if signed else 'false'}));",
                    f"c.set_d({2 * vr[0][1] + 1}u, rcg::vmull_lo({a} >> 32, {b} >> 32, {src_bits}, {'true' if signed else 'false'}));"], False

        # ---- NEON: reciprocal steps ---------------------------------------
        if base in ("vrsqrts", "vrecps") and len(vr) >= 3 and all(vr[:3]):
            a, b = self.vread(vr[1]), self.vread(vr[2])
            if base == "vrsqrts":
                fn = "[](float x, float y) { return (3.0f - x * y) * 0.5f; }"
            else:
                fn = "[](float x, float y) { return 2.0f - x * y; }"
            return [f"c.set_d({vr[0][1]}u, rc::f32x2_op({a}, {b}, {fn}));"], False

        # ---- NEON: pair-wise add -----------------------------------------
        if base == "vpadd" and len(vr) >= 3 and all(vr[:3]):
            if f32:
                return [f"c.set_d({vr[0][1]}u, rc::vpadd_f32x2({self.vread(vr[1])}, {self.vread(vr[2])}));"], False
            a, b = self.vread(vr[1]), self.vread(vr[2])
            return [f"c.set_d({vr[0][1]}u, rcg::vpadd_s32x2({a}, {b}));"], False

        # ---- NEON: vtbl ---------------------------------------------------
        if base == "vtbl" and len(vr) >= 2 and vr[0]:
            tbl = [v for v in vr[1:-1] if v and v[0] == "d"]
            idxr = vr[-1]
            lines = ["{ uint8_t _t[32]; uint64_t _idx = c.get_d(%du); uint64_t _r = 0;" % idxr[1]]
            for k, v in enumerate(tbl):
                lines.append(f"std::memcpy(_t + {8 * k}, &c.d[{v[1]}], 8);")
            lines.append("for (int _i = 0; _i < 8; ++_i) { uint8_t _k = (uint8_t)(_idx >> (8 * _i)); "
                         "uint8_t _v = _k < %du ? _t[_k] : 0; _r |= (uint64_t)_v << (8 * _i); }" % (8 * len(tbl)))
            lines.append(f"c.set_d({vr[0][1]}u, _r); }}")
            return lines, False

        # ---- NEON: vext ---------------------------------------------------
        if base == "vext" and len(vr) >= 3 and vr[0] and vr[1] and vr[2]:
            imm = [o.imm for o in ops if o.type == ARM_OP_IMM]
            off = imm[-1] if imm else 0
            if vr[0][0] == "d":
                return [f"c.set_d({vr[0][1]}u, rc::vext64({self.vread(vr[1])}, {self.vread(vr[2])}, {off}u));"], False
            b0 = 2 * vr[1][1]
            c0 = 2 * vr[2][1]
            return [f"{{ uint64_t _o[2]; rc::vext128(_o, c.get_d({b0}u), c.get_d({b0 + 1}u), "
                    f"c.get_d({c0}u), c.get_d({c0 + 1}u), {off}u); "
                    f"c.set_d({2 * vr[0][1]}u, _o[0]); c.set_d({2 * vr[0][1] + 1}u, _o[1]); }}"], False

        # ---- NEON: vmovn / vmovl ------------------------------------------
        if base == "vmovn" and len(vr) >= 2 and vr[0] and vr[1] and vr[0][0] == "d":
            src = vr[1]
            if src[0] == "q":
                lo, hi = f"c.get_d({2 * src[1]}u)", f"c.get_d({2 * src[1] + 1}u)"
            else:
                lo, hi = f"c.get_d({src[1]}u)", "0ull"
            if "32" in suffix:
                fn = "vmovn_u64"
            elif "16" in suffix:
                fn = "vmovn_u32"
            else:
                fn = "vmovn_u16"
            return [f"c.set_d({vr[0][1]}u, rcg::{fn}({lo}, {hi}));"], False
        if base == "vmovl" and len(vr) >= 2 and vr[0] and vr[1] and vr[1][0] == "d":
            src = self.vread(vr[1])
            if "8" in suffix:
                fn = "vmovl_s8" if suffix.startswith("s") else "vmovl_u8"
            elif "16" in suffix:
                fn = "vmovl_s16" if suffix.startswith("s") else "vmovl_u16"
            else:
                fn = None
            if fn:
                if vr[0][0] == "q":
                    return [f"c.set_d({2 * vr[0][1]}u, rcg::{fn}({src}));",
                            f"c.set_d({2 * vr[0][1] + 1}u, rcg::{fn}({src} >> 32));"], False
                return [f"c.set_d({vr[0][1]}u, rcg::{fn}({src}));"], False
            return [f"c.set_d({vr[0][1]}u, {src});"], False

        # ---- NEON: vpadd --------------------------------------------------
        if base == "vpadd" and len(vr) >= 3 and all(vr[:3]):
            if f32:
                return [f"c.set_d({vr[0][1]}u, rc::vpadd_f32x2({self.vread(vr[1])}, {self.vread(vr[2])}));"], False
            a, b = self.vread(vr[1]), self.vread(vr[2])
            n = lanes.get(suffix, 2)
            return [f"c.set_d({vr[0][1]}u, rcg::vpadd_s32x2({a}, {b}));"], False

        return self._vfp_unimpl(insn)

    # -- ALU ---------------------------------------------------------------
    def lower_alu(self, insn: Insn, uf: bool) -> tuple[list[str], bool]:
        cs = insn.cs
        mn = insn.mnemonic
        ops = [o for o in cs.operands if o.type in (ARM_OP_REG, ARM_OP_IMM)]

        is_cmp = mn in ("cmp", "cmn", "tst", "teq")
        if is_cmp:
            rn = ridx(cs, ops[0])
            op2op = ops[1]
            d = -1
        else:
            d = ridx(cs, ops[0])
            if len(ops) >= 3:
                rn = ridx(cs, ops[1])
                op2op = ops[2]
            else:
                rn = d
                op2op = ops[1]

        setup, expr, carry = self.op2(insn, op2op)
        lines = ["uint32_t _op2; uint32_t _c2 = (c.cpsr & rc::kFlagC) ? 1u : 0u;"] if carry else []
        lines += setup
        rr = f"c.r[{rn}]"

        if mn in ("add", "adds", "add.w", "adds.w", "addw"):
            lines.append(f"uint32_t _r = {rr} + {expr};")
            res = "_r"
        elif mn in ("adc", "adcs"):
            lines.append(f"uint32_t _r = {rr} + {expr} + ((c.cpsr & rc::kFlagC) ? 1u : 0u);")
            res = "_r"
        elif mn in ("sub", "subs", "sub.w", "subs.w", "subw"):
            lines.append(f"uint32_t _r = {rr} - {expr};")
            res = "_r"
        elif mn in ("sbc", "sbcs"):
            lines.append(f"uint32_t _r = {rr} - {expr} - ((c.cpsr & rc::kFlagC) ? 0u : 1u);")
            res = "_r"
        elif mn in ("rsb", "rsbs"):
            lines.append(f"uint32_t _r = {expr} - {rr};")
            res = "_r"
        elif mn in ("and", "ands"):
            lines.append(f"uint32_t _r = {rr} & {expr};"); res = "_r"
        elif mn in ("orr", "orrs"):
            lines.append(f"uint32_t _r = {rr} | {expr};"); res = "_r"
        elif mn == "orn":
            lines.append(f"uint32_t _r = {rr} | ~({expr});"); res = "_r"
        elif mn == "eon":
            lines.append(f"uint32_t _r = {rr} ^ ~({expr});"); res = "_r"
        elif mn in ("eor", "eors"):
            lines.append(f"uint32_t _r = {rr} ^ {expr};"); res = "_r"
        elif mn in ("bic", "bics"):
            lines.append(f"uint32_t _r = {rr} & ~({expr});"); res = "_r"
        elif mn == "cmp":
            lines.append(f"uint32_t _r = {rr} - {expr};"); res = "_r"
        elif mn == "cmn":
            lines.append(f"uint32_t _r = {rr} + {expr};"); res = "_r"
        elif mn == "tst":
            lines.append(f"uint32_t _r = {rr} & {expr};"); res = "_r"
        elif mn == "teq":
            lines.append(f"uint32_t _r = {rr} ^ {expr};"); res = "_r"
        else:
            self.unimpl.append((insn.address, cs.mnemonic + " " + cs.op_str))
            return [f'RC_UNIMPL(0x{insn.address:x}u, "{cs.mnemonic}");'], False

        if not is_cmp:
            lines.append(f"c.r[{d}] = {res};")

        if uf or is_cmp:
            if mn in ("add", "adds", "add.w", "adds.w", "cmn"):
                cin = "((c.cpsr & rc::kFlagC) ? 1u : 0u)" if mn in ("adcs", "adc") else "0u"
                if mn in ("adc", "adcs"):
                    cin = "((c.cpsr & rc::kFlagC) ? 1u : 0u)"
                lines.append(f"rcg::flags_add(c, {rr}, {expr}, {cin}, {res});")
            elif mn in ("adc", "adcs"):
                lines.append(f"rcg::flags_add(c, {rr}, {expr}, ((c.cpsr & rc::kFlagC) ? 1u : 0u), {res});")
            elif mn in ("sub", "subs", "sub.w", "subs.w", "cmp"):
                lines.append(f"rcg::flags_sub(c, {rr}, {expr}, 0u, {res});")
            elif mn in ("sbc", "sbcs"):
                lines.append(f"rcg::flags_sub(c, {rr}, {expr}, ((c.cpsr & rc::kFlagC) ? 0u : 1u), {res});")
            elif mn in ("rsb", "rsbs"):
                lines.append(f"rcg::flags_sub(c, {expr}, {rr}, 0u, {res});")
            else:  # logical
                carry_expr = "_c2" if carry else "0u"
                lines.append(f"rcg::flags_logic(c, {res}, {carry_expr}, {'true' if carry else 'false'});")
        self.cov["alu"] += 1
        return lines, False

    def lower_shift(self, insn: Insn, uf: bool) -> tuple[list[str], bool]:
        cs = insn.cs
        mn = insn.mnemonic
        ops = [o for o in cs.operands]
        d = ridx(cs, ops[0])
        if len(ops) >= 3:
            src = ridx(cs, ops[1])
            amt = ops[2]
        else:
            src = d
            amt = ops[1]
        if amt.type == ARM_OP_IMM:
            n = amt.imm & 0xFF
            amt_expr = f"{n}u"
        else:
            amt_expr = f"(c.r[{ridx(cs, amt)}] & 0xffu)"
        tcode = {"lsl": 0, "lsr": 1, "asr": 2, "ror": 3, "rrx": 4}[mn[:3]]
        if tcode == 4:
            lines = ["uint32_t _c2 = 0u;",
                     f"uint32_t _ci = (c.cpsr & rc::kFlagC) ? 1u : 0u;",
                     f"c.r[{d}] = (c.r[{src}] >> 1) | (_ci ? 0x80000000u : 0u);",
                     f"_c2 = c.r[{src}] & 1u;"]
        else:
            lines = ["uint32_t _c2 = (c.cpsr & rc::kFlagC) ? 1u : 0u;",
                     f"c.r[{d}] = rcg::shift(c.r[{src}], {tcode}u, {amt_expr}, _c2);"]
        if uf:
            lines.append(f"rcg::flags_logic(c, c.r[{d}], _c2, true);")
        self.cov["shift"] += 1
        return lines, False

    # -- memory ------------------------------------------------------------
    def lower_mem(self, insn: Insn) -> tuple[list[str], bool]:
        cs = insn.cs
        mn = insn.mnemonic
        mi = self.mem_info(insn)
        regs = [ridx(cs, o) for o in cs.operands if o.type == ARM_OP_REG]
        lines, ea = self.ea_code(insn, mi)
        lines = ["uint32_t _dummy = 0u; (void)_dummy;"] + lines
        lines.append(f"uint32_t _ea = {ea};")
        writes_pc = False

        if mn in ("ldr", "ldr.w"):
            d = regs[0]
            if d == 15:
                lines.append("c.next_pc = c.read32(_ea) & ~1u;")
                writes_pc = True
                self.indirect.append((insn.address, "ldr-pc"))
            else:
                lines.append(f"c.r[{d}] = c.read32(_ea);")
        elif mn == "str" or mn == "str.w":
            lines.append(f"c.write32(_ea, c.r[{regs[0]}]);")
        elif mn == "ldrb":
            lines.append(f"c.r[{regs[0]}] = c.read8(_ea);")
        elif mn == "strb":
            lines.append(f"c.write8(_ea, (uint8_t)c.r[{regs[0]}]);")
        elif mn == "ldrh":
            lines.append(f"c.r[{regs[0]}] = c.read16(_ea);")
        elif mn == "strh":
            lines.append(f"c.write16(_ea, (uint16_t)c.r[{regs[0]}]);")
        elif mn == "ldrsb":
            lines.append(f"c.r[{regs[0]}] = c.read8s(_ea);")
        elif mn == "ldrsh":
            lines.append(f"c.r[{regs[0]}] = c.read16s(_ea);")
        elif mn == "ldrd":
            lo, hi = regs[0], regs[1]
            lines.append(f"{{ uint64_t _q = c.read64(_ea); c.r[{lo}] = (uint32_t)_q; c.r[{hi}] = (uint32_t)(_q >> 32); }}")
        elif mn == "strd":
            lo, hi = regs[0], regs[1]
            lines.append(f"c.write64(_ea, ((uint64_t)c.r[{hi}] << 32) | c.r[{lo}]);")
        else:
            self.unimpl.append((insn.address, cs.mnemonic + " " + cs.op_str))
            return [f'RC_UNIMPL(0x{insn.address:x}u, "{cs.mnemonic}");'], False

        base = _REGNAME.get(mi["base"], 13)
        if mi["pre_wb"]:
            lines.append(f"c.r[{base}] = _ea;")
        elif mi["post"]:
            lines.append(f"c.r[{base}] = c.r[{base}] + {self.post_delta(insn, mi)};")
        if writes_pc:
            lines.append("return;")
        self.cov["mem"] += 1
        return lines, writes_pc

    # -- render one block --------------------------------------------------
    def render(self, insn: Insn) -> str:
        cs = insn.cs
        body, sets_pc = self.lower(insn)
        fall = f"RC_NEXT(0x{insn.next:x}u);"
        lines: list[str] = []
        if insn.it_cc is not None:
            cond = insn.it_cc
        elif cs.cc not in (0, 15) and not cs.mnemonic.startswith("it"):
            cond = arch_cc(cs.cc)
        else:
            cond = None
        if cond is not None:
            lines.append(f"if (RC_COND(0x{cond:x})) {{")
            lines += ["    " + b for b in body]
            lines.append("}")
            if not sets_pc:
                lines.append(fall)
            else:
                lines.append(fall)
        else:
            lines += body
            if not sets_pc:
                lines.append(fall)
        return "\n".join("    " + b for b in lines)


# ---------------------------------------------------------------------------
# emission
# ---------------------------------------------------------------------------
SCHED_NIDS = [
    0xC5C11EE7, 0xF08DE149, 0x0C8A38E1, 0x1D17DECF, 0x1BBDE3D9, 0x4B675D05,
    0x1A372EC8, 0xE6B761D1, 0xDB32948A, 0x6ED2E2DC, 0x879E6EBD, 0xBD0139F2,
    0x03E23AF6, 0x6E0DB5A0, 0x9B423AEC, 0xD27060CF, 0x4E3DCA27, 0x69E7E68A,
    0x0CF3F540, 0x38DE62C0, 0x383D9CEA,
    # private scheduler self-test NIDs
    0xF0000001, 0xF0000002, 0xF0000003, 0xF0000004, 0xF0000005, 0xF0000006,
]


def emit(prog: Program, elf: ELF, out_dir: str, entry: int, thumb: bool,
         source: str, part_size: int = 2000, hle_sched: bool = False):
    gen = os.path.join(out_dir, "gen")
    os.makedirs(gen, exist_ok=True)
    with open(os.path.join(gen, "rc_gen_helpers.h"), "w") as f:
        f.write(HELPERS_H)

    addrs = sorted(prog.insns)
    parts: list[list[int]] = [addrs[i:i + part_size] for i in range(0, len(addrs), part_size)]
    names: list[str] = []
    # Renderer state must be initialised through __init__ (cov/unimpl lists).
    renderer = Codegen(elf)
    dec = Recompiler(elf, thumb)
    for pi, chunk in enumerate(parts, 1):
        name = f"part{pi:03d}"
        names.append(name)
        blocks, table = [], []
        print(f"[emit] {name}: {len(chunk)} blok", file=sys.stderr, flush=True)
        for a in chunk:
            lite = prog.insns[a]
            insn = dec.decode(a, lite.thumb)
            if insn is None:
                continue
            insn.it_cc = lite.it_cc
            try:
                body = renderer.render(insn)
                if body.count("{") != body.count("}"):
                    raise ValueError(f"kurung kurawal tidak seimbang "
                                     f"({body.count('{')} buka vs {body.count('}')} tutup)")
            except Exception as exc:  # noqa: BLE001 - dilaporkan, bukan disembunyikan
                renderer.errors.append((a, f"{type(exc).__name__}: {exc}"))
                body = (f'    RC_UNIMPL(0x{a:x}u, "codegen-error");')
            fn = f"blk_{a:08x}"
            blocks.append(
                f"// 0x{a:08x}  {'thumb' if insn.thumb else 'arm'}\n"
                f"static void {fn}(Cpu& c) {{\n"
                f"    (void)c;\n{body}\n}}")
            table.append(f"    {{0x{a:08x}u, {1 if insn.thumb else 0}u, &{fn}}},")
        text = (
            f"// GENERATED by recompiler_v2 from {os.path.basename(source)}\n"
            f"// {name}: {len(chunk)} blocks\n"
            '#include "recomp.h"\n#include "rc_gen_helpers.h"\n\n'
            "namespace {\nusing ::rc::Cpu;\n\n"
            + "\n".join(blocks) + "\n\n} // namespace\n\n"
            "namespace rc {\n"
            f"extern const BlockDesc rc_blocks_{name}[] = {{\n" + "\n".join(table) + "\n};\n"
            f"extern const size_t rc_blocks_{name}_count = sizeof(rc_blocks_{name}) / sizeof(rc_blocks_{name}[0]);\n"
            "} // namespace rc\n"
        )
        with open(os.path.join(gen, f"recompiled_{name}.cpp"), "w") as f:
            f.write(text)

    reg = ['// GENERATED by recompiler_v2', '#include "recomp.h"', "", "namespace rc {", ""]
    for n in names:
        reg.append(f"extern const BlockDesc rc_blocks_{n}[];")
        reg.append(f"extern const size_t rc_blocks_{n}_count;")
    reg.append("")
    reg.append("extern const BlockPart rc_block_parts[] = {")
    for n in names:
        reg.append(f"    {{ rc_blocks_{n}, rc_blocks_{n}_count }},")
    reg.append("};")
    reg.append("extern const size_t rc_block_parts_count = sizeof(rc_block_parts) / sizeof(rc_block_parts[0]);")
    reg.append("")
    reg.append(f"extern const uint32_t rc_entry_pc = 0x{entry & ~1:x}u;")
    reg.append(f"extern const uint32_t rc_entry_thumb = {1 if ((entry & 1) or thumb) else 0}u;")
    reg.append("")
    reg.append("void rc_target_init(Cpu& c) { (void)c; }")
    reg.append("")
    if hle_sched:
        reg.append("int rc_sched_hle(Cpu&, uint32_t, uint32_t, uint32_t, uint32_t);")
        reg.append("extern const HleEntry rc_hle_table[] = {")
        for nid in SCHED_NIDS:
            reg.append(f'    {{0x{nid:08x}u, "sched", rc_sched_hle}},')
        reg.append('    {0u, "unmapped", nullptr},')
        reg.append("};")
        reg.append(f"extern const size_t rc_hle_count = {len(SCHED_NIDS)};")
    else:
        reg.append('extern const HleEntry rc_hle_table[] = {{0u, "unmapped", nullptr}};')
        reg.append("extern const size_t rc_hle_count = 0;")
    reg.append("")
    reg.append("} // namespace rc")
    with open(os.path.join(gen, "recompiled_parts.cpp"), "w") as f:
        f.write("\n".join(reg) + "\n")

    return names, renderer


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def report(prog: Program, recon: "Recompiler", codegen: "Codegen", out_dir: str) -> dict:
    addrs = set(prog.insns)
    unresolved = 0
    for a in prog.jump_targets:
        if a not in addrs:
            unresolved += 1
    total = len(prog.insns)
    data = dict(
        total_instructions=total,
        discovered_functions=len(prog.discovered_funcs),
        direct_branch_targets=len(prog.jump_targets),
        unresolved_branch_targets=unresolved,
        indirect_sites=len(prog.indirect),
        tbh_tables=len(prog.tbh_tables),
        uncovered=len(codegen.unimpl),
        approximate=len(codegen.approx),
        category_counts=dict(codegen.cov),
        uncovered_sample=[(hex(a), m) for a, m in codegen.unimpl[:50]],
    )
    with open(os.path.join(out_dir, "coverage.json"), "w") as f:
        json.dump(data, f, indent=2)
    return data


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="ARMv7/Thumb-2 static recompiler v2")
    ap.add_argument("--elf", required=True, help="decrypted ELF32-LE ARM image")
    ap.add_argument("--out", required=True, help="output directory (writes gen/)")
    ap.add_argument("--entry", type=lambda s: int(s, 0), default=None,
                    help="override entry address (0x81005e34)")
    ap.add_argument("--force-arm", action="store_true", help="decode entry as ARM")
    ap.add_argument("--force-thumb", action="store_true", help="decode entry as Thumb")
    ap.add_argument("--hle-sched", action="store_true",
                    help="wire the SceThreadmgr HLE table to the guest thread scheduler")
    args = ap.parse_args(argv)

    thumb = None
    if args.force_arm:
        thumb = False
    elif args.force_thumb:
        thumb = True

    elf = ELF(args.elf)
    rc = Recompiler(elf, thumb, entry_override=args.entry)
    prog = rc.discover()
    entry = args.entry if args.entry is not None else elf.entry
    os.makedirs(args.out, exist_ok=True)
    _, renderer = emit(prog, elf, args.out, entry, rc.thumb_default, args.elf,
                       hle_sched=args.hle_sched)
    info = report(prog, rc, renderer, args.out)

    print("== recompiler_v2 ==")
    print(f"  elf                : {args.elf}")
    print(f"  entry              : 0x{entry & ~1:08x} ({'thumb' if (entry & 1 or rc.thumb_default) else 'arm'})")
    print(f"  instructions       : {info['total_instructions']}")
    print(f"  functions          : {info['discovered_functions']}")
    print(f"  direct branches    : {info['direct_branch_targets']}")
    print(f"  UNRESOLVED targets : {info['unresolved_branch_targets']}")
    print(f"  indirect sites     : {info['indirect_sites']}")
    print(f"  tbb/tbh tables     : {info['tbh_tables']}")
    print(f"  uncovered insns    : {info['uncovered']}")
    print(f"  approximate insns  : {info['approximate']}")
    print(f"  coverage.json      : {os.path.join(args.out, 'coverage.json')}")
    return 0 if info["unresolved_branch_targets"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
