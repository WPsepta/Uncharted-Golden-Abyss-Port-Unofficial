#!/usr/bin/env python3
"""self2elf.py <input.self> [-o output.elf]

Membuka bungkus SELF (PS Vita) menjadi ELF32 biasa.

PENTING: ini hanya membongkar wrapper SELF dan mendekompresi segmen.
Segmen yang masih TERENKRIPSI (encryption == 1) TIDAK bisa dibuka di sini -
file seperti itu harus didekripsi dulu (mis. FAGDec di Vita). Tool akan
menolak dengan jelas alih-alih menghasilkan ELF sampah.

Format mengikuti vita-toolchain/src/self.h:
  SCE_header: magic "SCE\\0", version, sdk_type, header_type, metadata_offset,
              lalu field u64: header_len, elf_filesize, self_filesize, unknown,
              self_offset, appinfo_offset, elf_offset, phdr_offset, shdr_offset,
              section_info_offset, sceversion_offset, controlinfo_offset,
              controlinfo_size, padding
  segment_info: offset, length, compression (1=uncompressed, 2=zlib),
                encryption (1=encrypted, 2=plain)
"""
from __future__ import annotations

import argparse
import struct
import sys
import zlib

SCE_MAGIC = 0x00454353  # "SCE\0"


class SelfError(Exception):
    pass


def parse_self(data: bytes) -> dict:
    if len(data) < 0x80 or struct.unpack_from("<I", data, 0)[0] != SCE_MAGIC:
        raise SelfError("bukan file SELF (magic bukan 'SCE\\0')")
    (magic, version, sdk_type, header_type, metadata_offset) = struct.unpack_from("<IIHHI", data, 0)
    fields = struct.unpack_from("<14Q", data, 0x10)
    (header_len, elf_filesize, self_filesize, unknown, self_offset,
     appinfo_offset, elf_offset, phdr_offset, shdr_offset,
     section_info_offset, sceversion_offset, controlinfo_offset,
     controlinfo_size, padding) = fields
    return dict(version=version, sdk_type=sdk_type, header_type=header_type,
                metadata_offset=metadata_offset, header_len=header_len,
                elf_filesize=elf_filesize, self_filesize=self_filesize,
                self_offset=self_offset, appinfo_offset=appinfo_offset,
                elf_offset=elf_offset, phdr_offset=phdr_offset,
                shdr_offset=shdr_offset, section_info_offset=section_info_offset,
                sceversion_offset=sceversion_offset,
                controlinfo_offset=controlinfo_offset,
                controlinfo_size=controlinfo_size)


def self_to_elf(data: bytes) -> tuple[bytes, dict]:
    hdr = parse_self(data)

    # Embedded ELF header (deskripsi ELF asli di dalam SELF).
    if hdr["elf_offset"] + 52 > len(data):
        raise SelfError("elf_offset di luar file")
    ehdr = data[hdr["elf_offset"]:hdr["elf_offset"] + 52]
    if ehdr[:4] != b"\x7fELF":
        raise SelfError("header ELF di dalam SELF tidak valid")
    (e_ident_rest, e_type, e_machine, e_version, e_entry, e_phoff, e_shoff,
     e_flags, e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum,
     e_shstrndx) = struct.unpack_from("<12sHHIIIIIHHHHHH", ehdr, 4)

    phdrs = []
    for i in range(e_phnum):
        off = hdr["phdr_offset"] + i * 32
        phdrs.append(list(struct.unpack_from("<IIIIIIII", data, off)))

    sinfos = []
    for i in range(e_phnum):
        off = hdr["section_info_offset"] + i * 32
        sinfos.append(struct.unpack_from("<QQQQ", data, off))

    # Kumpulkan isi segmen (setelah dekompresi).
    segments = []
    for i, (soff, slen, comp, enc) in enumerate(sinfos):
        if enc == 1:
            raise SelfError(
                f"segmen {i} masih TERENKRIPSI (encryption=1) - SELF ini belum "
                f"didekripsi. Jalankan dekripsi (mis. FAGDec di Vita) dulu.")
        if soff + slen > len(data):
            raise SelfError(f"segmen {i} di luar file")
        raw = data[soff:soff + slen]
        if comp == 2:
            raw = zlib.decompress(raw)
        elif comp != 1:
            raise SelfError(f"segmen {i}: compression={comp} tidak dikenal")
        segments.append(raw)

    # Bangun ELF32-LE ARM standar: Ehdr(52) + Phdr(32*n) + data segmen.
    out = bytearray()
    phoff = 52
    data_start = phoff + 32 * e_phnum
    data_start = (data_start + 15) & ~15
    offsets = []
    cur = data_start
    for i, seg in enumerate(segments):
        offsets.append(cur)
        cur += len(seg)
        cur = (cur + 15) & ~15
    total = cur

    ehdr_out = struct.pack(
        "<4sBBBBB7xHHIIIIIHHHHHH",
        b"\x7fELF", 1, 1, 1, 0, 0,
        e_type, e_machine, e_version, e_entry, phoff, 0,
        e_flags, 52, 32, e_phnum, 0, 0, 0)
    out += ehdr_out
    for i, p in enumerate(phdrs):
        (p_type, _p_offset, p_vaddr, p_paddr, _p_filesz, p_memsz, p_flags, p_align) = p
        out += struct.pack("<IIIIIIII", p_type, offsets[i], p_vaddr, p_paddr,
                           len(segments[i]), p_memsz, p_flags, p_align)
    out += b"\0" * (data_start - len(out))
    for i, seg in enumerate(segments):
        out += seg
        pad = ((len(out) + 15) & ~15) - len(out)
        out += b"\0" * pad
    return bytes(out), dict(hdr=hdr, e_entry=e_entry, e_phnum=e_phnum,
                            segs=[(len(s), s[0]) for s in [(seg, s) for seg, s in zip(segments, sinfos)]])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("self_file")
    ap.add_argument("-o", "--out", default=None)
    args = ap.parse_args()

    data = open(args.self_file, "rb").read()
    try:
        elf, info = self_to_elf(data)
    except SelfError as exc:
        print(f"GAGAL: {exc}")
        return 2
    out = args.out or (args.self_file.rsplit(".", 1)[0] + ".elf")
    with open(out, "wb") as f:
        f.write(elf)
    print(f"OK: {args.self_file} -> {out}")
    print(f"    entry=0x{info['e_entry']:08x} phnum={info['e_phnum']} elf_size={len(elf)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
