# -*- coding: utf-8 -*-
"""Inspect the decrypted EBOOT ELF (Elf64 big-endian PPU)."""
import struct, re, sys

path = r"C:\Users\ranxi\Documents\deepseek-harness\ps3trans\data\rpcs3-debug\decrypt\EBOOT.elf"
d = open(path, "rb").read()
print("size", len(d))
e_type, e_machine, e_version = struct.unpack_from(">HHI", d, 16)
e_entry, e_phoff, e_shoff = struct.unpack_from(">QQQ", d, 24)
e_flags = struct.unpack_from(">I", d, 48)[0]
e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(">HHHHHH", d, 52)
print(f"type={e_type} machine={e_machine} entry={e_entry:#x} phoff={e_phoff:#x} shoff={e_shoff:#x} "
      f"phnum={e_phnum} shnum={e_shnum}")
for i in range(e_phnum):
    p = e_phoff + i * e_phentsize
    p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = \
        struct.unpack_from(">IIQQQQQQ", d, p)
    seg = d[p_offset:p_offset + p_filesz]
    cnt = min(len(seg), 300000)
    printable = sum(1 for b in seg[:cnt] if 32 <= b < 127) / max(1, cnt)
    print(f"ph{i:3d}: type={p_type:#x} flags={p_flags:#x} off={p_offset:#010x} filesz={p_filesz:#010x} "
          f"memsz={p_memsz:#010x} printable={printable:.2f} head={seg[:16].hex()}")

# section headers (Elf64_Shdr = 64 bytes)
if e_shoff and e_shnum:
    shstr = struct.unpack_from(">Q", d, e_shoff + e_shstrndx * e_shentsize + 24)[0]
    for i in range(min(e_shnum, 40)):
        p = e_shoff + i * e_shentsize
        name, typ, flags, addr, off, size = struct.unpack_from(">IIQQQQ", d, p)
        nm = d[shstr + name:shstr + name + 40].split(b"\x00")[0].decode("latin1", "replace")
        print(f"sh{i:2d}: {nm:22s} type={typ} off={off:#x} size={size:#x}")
