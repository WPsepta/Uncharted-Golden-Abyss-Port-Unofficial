#!/usr/bin/env python3
"""verify_main_elf.py <elf> [--stub-map <stub_nid_map.inc>]

Memeriksa apakah sebuah ELF (hasil dekripsi SELF) memang executable UTAMA
Uncharted: Golden Abyss (PCSA00029), bukan modul lain (.suprx, lib, dsb).

Pemeriksaan WAJIB:
  * ELF32 little-endian ARM
  * ada PT_LOAD eksekusi yang menutupi 0x81000000 (image di-link di sana)
  * ukuran kode eksekusi cukup besar untuk game AAA (bukan modul kecil)
  * >90% stub import dari stub_nid_map.inc ada di dalam kode eksekusi
    (peta itu dibuat dari ELF utama Uncharted yang asli)
  * semua stub SceGxm (0x81813xxx) ada di dalam kode eksekusi

Info (tidak dijadikan syarat): keberadaan NID module_start 0x935CD196,
string identitas judul. e_entry pada eboot NPDRM tidak selalu valid, jadi
tidak dipakai sebagai syarat.

Exit code 0 = semua pemeriksaan wajib lulus, 1 = gagal.
"""
from __future__ import annotations

import argparse
import re
import struct
import sys

from rcelf import ELF, ElfError

MEM_BASE = 0x81000000
MEM_END = 0x81800000
MIN_TEXT_BYTES = 2 * 1024 * 1024  # game utama pasti > 2 MiB kode
NID_MODULE_START = 0x935CD196


def parse_stub_map(path: str) -> list[int]:
    addrs: list[int] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"\s*(0x[0-9a-fA-F]+):\s*\((0x[0-9a-fA-F]+),", line)
                if m:
                    addrs.append(int(m.group(1), 16))
    except OSError:
        pass
    return addrs


def phdrs(e: ELF) -> list[tuple[int, int, int, int, int, int, int, int]]:
    """(type, offset, vaddr, paddr, filesz, memsz, flags, align) dari raw ELF."""
    out = []
    for i in range(e.phnum):
        off = e.phoff + i * e.phentsize
        out.append(struct.unpack_from("<IIIIIIII", e.raw, off))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("elf")
    ap.add_argument("--stub-map", default="tools/stub_nid_map.inc")
    args = ap.parse_args()

    try:
        e = ELF(args.elf)
    except (ElfError, OSError) as exc:
        print(f"FAIL  tidak bisa membaca ELF: {exc}")
        return 1

    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append((name, ok, detail))

    check("ELF32 little-endian ARM", e.e_machine == 40, f"machine={e.e_machine}")

    ph = phdrs(e)
    exec_segs = [p for p in ph if p[0] == 1 and (p[6] & 0x1)]
    text_bytes = sum(p[4] for p in exec_segs)
    covers_base = any(p[2] <= MEM_BASE < p[2] + p[4] for p in ph if p[0] == 1)
    check("PT_LOAD menutupi 0x81000000", covers_base,
          f"segments={[hex(p[2]) for p in ph if p[0] == 1]}")
    check(f"ukuran kode eksekusi >= {MIN_TEXT_BYTES // (1024 * 1024)} MiB",
          text_bytes >= MIN_TEXT_BYTES, f"{text_bytes} byte di {len(exec_segs)} PT_LOAD")

    def in_exec(a: int) -> bool:
        return any(p[2] <= a < p[2] + p[4] for p in exec_segs)

    stub_addrs = parse_stub_map(args.stub_map)
    if stub_addrs:
        hit = sum(1 for a in stub_addrs if in_exec(a))
        check("stub import peta asli ada di dalam kode", hit / len(stub_addrs) > 0.9,
              f"{hit}/{len(stub_addrs)} stub cocok")
        gxm = [a for a in stub_addrs if 0x81813000 <= a < 0x81814000]
        gxm_hit = sum(1 for a in gxm if in_exec(a))
        check("stub SceGxm peta asli ada di dalam kode", bool(gxm) and gxm_hit == len(gxm),
              f"{gxm_hit}/{len(gxm)} stub 0x81813xxx cocok")
    else:
        print(f"catatan: peta stub tidak ditemukan/dibaca: {args.stub_map}")

    has_mod_start = struct.pack("<I", NID_MODULE_START) in e.raw
    print(f"info  NID module_start 0x{NID_MODULE_START:08x} ada di image: "
          f"{'ya' if has_mod_start else 'tidak'}")
    for needle in (b"PCSA00029", b"Uncharted", b"Golden Abyss"):
        print(f"info  string {needle.decode()!r} ditemukan di image: "
              f"{'ya' if needle in e.raw else 'tidak'}")

    print(f"== verify_main_elf: {args.elf} ==")
    ok_all = True
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name:45s} ({detail})")
        ok_all = ok_all and ok
    print()
    if ok_all:
        print("VERDICT: ELF ini kandidat kuat executable UTAMA Uncharted: Golden Abyss.")
        return 0
    print("VERDICT: BUKAN (atau bukan bukti cukup) executable utama Uncharted.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
