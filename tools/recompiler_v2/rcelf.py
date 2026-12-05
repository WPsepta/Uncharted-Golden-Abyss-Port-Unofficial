"""rcelf.py — minimal, dependency-free ELF32 little-endian ARM reader.

Only what the static recompiler needs:
  * program headers (PT_LOAD) -> sparse guest memory
  * section headers (bounds, flags)
  * symbol table   (STT_FUNC)  -> function entry points
  * entry point

No relocation processing is done here; for a *linked* Vita ELF the loader
addresses are already baked into the image, which is all the recompiler
consumes.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

PT_LOAD = 1
SHT_SYMTAB = 2
SHT_DYNSYM = 11
STT_FUNC = 2
STT_OBJECT = 1
SHF_EXECINSTR = 0x4
SHF_ALLOC = 0x2


@dataclass
class Segment:
    vaddr: int
    offset: int
    filesz: int
    memsz: int
    flags: int
    data: bytes


@dataclass
class Section:
    name: str
    sh_type: int
    flags: int
    addr: int
    offset: int
    size: int
    entsize: int


@dataclass
class Symbol:
    name: str
    value: int
    size: int
    info: int
    shndx: int

    @property
    def type(self) -> int:
        return self.info & 0xF

    @property
    def is_func(self) -> bool:
        return self.type == STT_FUNC and self.value != 0

    @property
    def thumb(self) -> bool:
        return bool(self.value & 1)

    @property
    def addr(self) -> int:
        return self.value & ~1


class ElfError(Exception):
    pass


class ELF:
    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            self.raw = f.read()
        self._parse_header()
        self._parse_phdrs()
        self._parse_shdrs()
        self._parse_symbols()
        self.segments.sort(key=lambda s: s.vaddr)
        self._bounds = (self.segments[0].vaddr,
                        max(s.vaddr + s.memsz for s in self.segments)) \
            if self.segments else (0, 0)

    # ------------------------------------------------------------------ parse
    def _parse_header(self) -> None:
        b = self.raw
        if len(b) < 52:
            raise ElfError("file too short for ELF32 header")
        if b[:4] != b"\x7fELF":
            raise ElfError("not an ELF file (magic mismatch)")
        if b[4] != 1:
            raise ElfError("not ELF32 (EI_CLASS=%d)" % b[4])
        if b[5] != 1:
            raise ElfError("not little-endian (EI_DATA=%d)" % b[5])
        (self.e_type, self.e_machine, _ver, self.entry, self.phoff, self.shoff,
         self.flags, self.ehsize, self.phentsize, self.phnum, self.shentsize,
         self.shnum, self.shstrndx) = struct.unpack_from("<HHIIIIIHHHHHH", b, 16)
        if self.e_machine != 40:
            raise ElfError("not ARM (e_machine=%d)" % self.e_machine)

    def _parse_phdrs(self) -> None:
        self.segments: list[Segment] = []
        b = self.raw
        for i in range(self.phnum):
            off = self.phoff + i * self.phentsize
            if off + 32 > len(b):
                break
            (p_type, p_off, p_vaddr, _p_paddr, p_filesz, p_memsz,
             p_flags, _p_align) = struct.unpack_from("<IIIIIIII", b, off)
            if p_type != PT_LOAD:
                continue
            self.segments.append(Segment(p_vaddr, p_off, p_filesz, p_memsz,
                                         p_flags, b[p_off:p_off + p_filesz]))

    def _parse_shdrs(self) -> None:
        self.sections: list[Section] = []
        b = self.raw
        raw = []
        for i in range(self.shnum):
            off = self.shoff + i * self.shentsize
            if off + 40 > len(b):
                break
            raw.append(struct.unpack_from("<IIIIIIIIII", b, off))
        # string table
        strtab = b""
        if 0 <= self.shstrndx < len(raw):
            st_off, st_size = raw[self.shstrndx][4], raw[self.shstrndx][5]
            strtab = b[st_off:st_off + st_size]

        def name(n: int) -> str:
            if not strtab or n >= len(strtab):
                return ""
            end = strtab.find(b"\0", n)
            return strtab[n:end].decode("latin-1") if end >= 0 else ""

        for (sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size,
             _link, _info, _align, sh_entsize) in raw:
            self.sections.append(Section(name(sh_name), sh_type, sh_flags,
                                         sh_addr, sh_offset, sh_size, sh_entsize))

    def _parse_symbols(self) -> None:
        self.symbols: list[Symbol] = []
        b = self.raw
        for sec in self.sections:
            if sec.sh_type not in (SHT_SYMTAB, SHT_DYNSYM) or not sec.entsize:
                continue
            stroff = stsize = 0
            # sh_link points at the associated string table section
            idx = self.sections.index(sec)
            if idx < len(self.sections):
                link = struct.unpack_from("<I", b, self.shoff + idx * self.shentsize + 24)[0]
                if 0 <= link < len(self.sections):
                    stroff = self.sections[link].offset
                    stsize = self.sections[link].size
            strtab = b[stroff:stroff + stsize]
            n = sec.size // sec.entsize
            for k in range(n):
                off = sec.offset + k * sec.entsize
                if off + 16 > len(b):
                    break
                st_name, st_value, st_size, st_info, _other, st_shndx = \
                    struct.unpack_from("<IIIBBH", b, off)
                nm = ""
                if strtab and st_name < len(strtab):
                    end = strtab.find(b"\0", st_name)
                    nm = strtab[st_name:end].decode("latin-1") if end >= 0 else ""
                self.symbols.append(Symbol(nm, st_value, st_size, st_info, st_shndx))

    # ------------------------------------------------------------------ query
    @property
    def bounds(self) -> tuple[int, int]:
        return self._bounds

    def contains(self, addr: int, size: int = 1) -> bool:
        for s in self.segments:
            if s.vaddr <= addr and addr + size <= s.vaddr + s.filesz:
                return True
        return False

    def read(self, addr: int, n: int) -> bytes | None:
        out = bytearray()
        cur = addr
        left = n
        for s in self.segments:
            if cur < s.vaddr or cur >= s.vaddr + s.filesz:
                continue
            take = min(left, s.vaddr + s.filesz - cur)
            o = cur - s.vaddr
            out += s.data[o:o + take]
            cur += take
            left -= take
            if left == 0:
                return bytes(out)
        if left == 0:
            return bytes(out)
        return None

    def read_u8(self, addr: int) -> int | None:
        r = self.read(addr, 1)
        return r[0] if r else None

    def read_u16(self, addr: int) -> int | None:
        r = self.read(addr, 2)
        return struct.unpack("<H", r)[0] if r else None

    def read_u32(self, addr: int) -> int | None:
        r = self.read(addr, 4)
        return struct.unpack("<I", r)[0] if r else None

    def section_at(self, addr: int) -> Section | None:
        for s in self.sections:
            if s.addr <= addr < s.addr + s.size and s.size:
                return s
        return None

    def func_symbols(self) -> list[Symbol]:
        seen: set[int] = set()
        out: list[Symbol] = []
        for s in self.symbols:
            if s.is_func and s.addr not in seen:
                seen.add(s.addr)
                out.append(s)
        return out

    def thumb_hint(self) -> bool:
        """True if the image is Thumb by default (entry bit 0 or Thumb funcs)."""
        if self.entry & 1:
            return True
        funcs = self.func_symbols()
        if funcs:
            thumb = sum(1 for f in funcs if f.thumb)
            return thumb * 2 >= len(funcs)
        return True
