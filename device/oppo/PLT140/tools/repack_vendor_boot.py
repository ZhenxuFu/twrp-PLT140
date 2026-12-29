#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
repack_vendor_boot.py - OPPO PLT140 (MT6835) TWRP ramdisk -> vendor_boot

What it does
------------
Takes the stock vendor_boot_a.img (vendor_boot v4, two vendor ramdisk fragments:
  #0 "platform" (normal boot, lib/modules + first_stage_ramdisk ...)
  #1 "recovery" (ColorOS phoenix recovery root)
and replaces ONLY fragment #1 with the TWRP recovery ramdisk.

Why
---
* boot / init_boot stay untouched (GKI kernel stays stock, KernelSU in init_boot keeps working).
* vendor ramdisk fragment #0 (kernel modules, first stage, panel/touch drivers) stays stock.
* bootloader loads the "recovery" fragment only in recovery mode.

Requirements: Python 3.8+.  For compressing the ramdisk you need `lz4`
(pip3 install lz4) OR pass --lz4-cli <path-to-lz4-binary>.

Usage
-----
# uses out/.../recovery/root produced by the TWRP build (packs cpio + lz4 itself)
python3 repack_vendor_boot.py \
    --stock stock/vendor_boot_a.img \
    --recovery-root out/target/product/PLT140/recovery/root \
    --out vendor_boot-twrp-PLT140.img \
    --avbtool out/host/linux-x86/bin/avbtool

# or use an already compressed cpio (e.g. made by mkbootfs | lz4 -l)
python3 repack_vendor_boot.py --stock stock/vendor_boot_a.img \
    --recovery-ramdisk ramdisk-recovery.cpio.lz4 --out vendor_boot-twrp-PLT140.img

# self test: rebuild with the stock recovery fragment, expect byte identical
python3 repack_vendor_boot.py --stock stock/vendor_boot_a.img --stock-check
"""
import argparse
import os
import stat
import struct
import subprocess
import sys

MAGIC = b"VNDRBOOT"
HDR_SIZE = 2128
PAGE = 4096
LZ4_LEGACY_MAGIC = b"\x02\x21\x4c\x18"
LZ4_BLOCK_MAX = 8 * 1024 * 1024 
RAMDISK_TYPE_RECOVERY = 2
RAMDISK_NAME_RECOVERY = b"recovery"


def align(n, page=PAGE):
    return (n + page - 1) // page * page


# --------------------------------------------------------------------------- parse
def parse_vendor_boot(d):
    if d[:8] != MAGIC:
        raise ValueError("not a vendor_boot image")
    (ver, page, kaddr, raddr, rsize) = struct.unpack_from("<5I", d, 8)
    cmdline = d[28:28 + 2048]
    tags = struct.unpack_from("<I", d, 2076)[0]
    name = d[2080:2096]
    hsize, dtbsize = struct.unpack_from("<2I", d, 2096)
    dtbaddr = struct.unpack_from("<Q", d, 2104)[0]
    tblsize, tblnum, tblent, bcfgsize = struct.unpack_from("<4I", d, 2112)

    off = page  # header is padded to page size
    vram = d[off:off + rsize]
    off += align(rsize, page)
    dtb = d[off:off + dtbsize]
    off += align(dtbsize, page)
    tbl = d[off:off + tblsize]
    off += align(tblsize, page)
    bcfg = d[off:off + bcfgsize]
    off += align(bcfgsize, page)

    entries = []
    for i in range(tblnum):
        e = tbl[i * tblent:(i + 1) * tblent]
        size, offset, rtype = struct.unpack_from("<3I", e, 0)
        rname = e[12:44].split(b"\x00")[0]
        board_ids = e[44:44 + 64]
        entries.append({"size": size, "offset": offset, "type": rtype,
                        "name": rname, "board_ids": board_ids, "raw": e[:108]})
    return {
        "ver": ver, "page": page, "kaddr": kaddr, "raddr": raddr,
        "rsize": rsize, "cmdline": cmdline, "tags": tags, "name": name,
        "hsize": hsize, "dtbsize": dtbsize, "dtbaddr": dtbaddr,
        "tblsize": tblsize, "tblnum": tblnum, "tblent": tblent,
        "bcfgsize": bcfgsize, "vram": vram, "dtb": dtb, "tbl": tbl,
        "bcfg": bcfg, "entries": entries, "img_size": off,
    }


def make_entry(size, offset, rtype, name, board_ids=b"\x00" * 64):
    e = bytearray(108)
    struct.pack_into("<3I", e, 0, size, offset, rtype)
    e[12:12 + len(name)] = name[:32]
    e[44:44 + 64] = board_ids[:64]
    return bytes(e)


# --------------------------------------------------------------------------- compress
def lz4_legacy_compress(data, lz4_cli=None):
    """Produce Android 'legacy' lz4 stream (magic 02 21 4c 18 + 8MB blocks)."""
    if lz4_cli:
        p = subprocess.run([lz4_cli, "-l", "-12", "--favor-decSpeed", "-c"],
                           input=data, stdout=subprocess.PIPE)
        if p.returncode != 0:
            raise RuntimeError("lz4 cli failed")
        return p.stdout
    try:
        import lz4.block  # type: ignore
    except ImportError:
        raise SystemExit("need python 'lz4' module (pip3 install lz4) or pass --lz4-cli")
    out = bytearray(LZ4_LEGACY_MAGIC)
    for i in range(0, len(data), LZ4_BLOCK_MAX):
        chunk = data[i:i + LZ4_BLOCK_MAX]
        comp = lz4.block.compress(chunk, mode="default", store_size=False)
        out += struct.pack("<I", len(comp)) + comp
    return bytes(out)


# --------------------------------------------------------------------------- cpio pack
def pack_cpio(root):
    """Build a newc (070701) cpio archive from a directory tree (Linux)."""
    buf = bytearray()
    ino = 1

    def emit(path, name, st, data=b""):
        nonlocal ino
        namesize = len(name.encode()) + 1
        mode = st.st_mode
        buf.extend(b"070701")
        buf.extend(b"%08X" % ino); ino += 1
        buf.extend(b"%08X" % mode)
        buf.extend(b"%08X" % 0)  # uid
        buf.extend(b"%08X" % 0)  # gid
        buf.extend(b"%08X" % (2 if stat.S_ISDIR(mode) else 1))  # nlink
        buf.extend(b"%08X" % int(st.st_mtime))
        buf.extend(b"%08X" % len(data))
        buf.extend(b"%08X" % 0)  # devmajor
        buf.extend(b"%08X" % 0)  # devminor
        buf.extend(b"%08X" % (os.major(st.st_rdev) if stat.S_ISCHR(mode) or stat.S_ISBLK(mode) else 0))
        buf.extend(b"%08X" % (os.minor(st.st_rdev) if stat.S_ISCHR(mode) or stat.S_ISBLK(mode) else 0))
        buf.extend(b"%08X" % namesize)
        buf.extend(b"%08X" % 0)  # check
        buf.extend(name.encode() + b"\x00")
        while len(buf) % 4:
            buf.append(0)
        buf.extend(data)
        while len(buf) % 4:
            buf.append(0)

    root = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort(); filenames.sort()
        # directory entries for sub-directories
        for d in dirnames:
            p = os.path.join(dirpath, d)
            st = os.lstat(p)
            name = os.path.relpath(p, root).replace(os.sep, "/")
            emit(p, name, st)
        for f in filenames:
            p = os.path.join(dirpath, f)
            st = os.lstat(p)
            name = os.path.relpath(p, root).replace(os.sep, "/")
            if stat.S_ISLNK(st.st_mode):
                emit(p, name, st, os.readlink(p).encode())
            elif stat.S_ISREG(st.st_mode):
                with open(p, "rb") as fp:
                    emit(p, name, st, fp.read())
            # device nodes / sockets: skip

    # trailer
    tr = b"TRAILER!!!\x00"
    buf.extend(b"070701")
    for _ in range(8):
        buf.extend(b"%08X" % 0)
    buf.extend(b"%08X" % len(tr))
    buf.extend(b"%08X" % 0)
    buf.extend(tr)
    while len(buf) % 4:
        buf.append(0)
    return bytes(buf)


# --------------------------------------------------------------------------- rebuild
def rebuild(stock, new_recovery_frag):
    """Rebuild vendor_boot with stock fragment #0 kept, recovery fragment replaced."""
    s = stock
    entries = s["entries"]
    frags = []
    for i, e in enumerate(entries):
        raw = s["vram"][e["offset"]:e["offset"] + e["size"]]
        if e["type"] == RAMDISK_TYPE_RECOVERY:
            frags.append({"type": e["type"], "name": e["name"], "data": new_recovery_frag})
        else:
            frags.append({"type": e["type"], "name": e["name"], "data": raw})

    vram = bytearray()
    new_entries = []
    for f in frags:
        off = len(vram)
        vram += f["data"]
        new_entries.append(make_entry(len(f["data"]), off, f["type"], f["name"]))

    tbl = b"".join(new_entries)
    page = s["page"]
    hdr = bytearray(HDR_SIZE)
    hdr[0:8] = MAGIC
    struct.pack_into("<5I", hdr, 8, s["ver"], page, s["kaddr"], s["raddr"], len(vram))
    hdr[28:28 + 2048] = s["cmdline"]
    struct.pack_into("<I", hdr, 2076, s["tags"])
    hdr[2080:2096] = s["name"]
    struct.pack_into("<2I", hdr, 2096, s["hsize"], len(s["dtb"]))
    struct.pack_into("<Q", hdr, 2104, s["dtbaddr"])
    struct.pack_into("<4I", hdr, 2112, len(tbl), len(new_entries), s["tblent"], len(s["bcfg"]))

    img = bytearray()
    img += hdr
    img += b"\x00" * (align(len(hdr), page) - len(hdr))
    img += vram
    img += b"\x00" * (align(len(vram), page) - len(vram))
    img += s["dtb"]
    img += b"\x00" * (align(len(s["dtb"]), page) - len(s["dtb"]))
    img += tbl
    img += b"\x00" * (align(len(tbl), page) - len(tbl))
    img += s["bcfg"]
    img += b"\x00" * (align(len(s["bcfg"]), page) - len(s["bcfg"]))
    return bytes(img)


def main():
    ap = argparse.ArgumentParser(description="repack vendor_boot for OPPO PLT140 TWRP")
    ap.add_argument("--stock", required=True, help="stock vendor_boot_a.img")
    ap.add_argument("--recovery-root", help="TWRP recovery root dir (out/target/product/PLT140/recovery/root)")
    ap.add_argument("--recovery-ramdisk", help="already lz4-legacy compressed recovery ramdisk (cpio)")
    ap.add_argument("--out", help="output vendor_boot image")
    ap.add_argument("--avbtool", help="path to avbtool (optional): adds hash footer like stock")
    ap.add_argument("--lz4-cli", help="use lz4 binary for compression instead of python-lz4")
    ap.add_argument("--stock-check", action="store_true", help="rebuild with stock fragments; must equal stock")
    args = ap.parse_args()

    stock_raw = open(args.stock, "rb").read()
    stock = parse_vendor_boot(stock_raw)
    orig_size = stock["img_size"]
    print("stock vendor_boot: ver=%d page=%d ramdisk=%d dtb=%d entries=%d img=%d" % (
        stock["ver"], stock["page"], stock["rsize"], stock["dtbsize"], stock["tblnum"], orig_size))
    for i, e in enumerate(stock["entries"]):
        print("  frag%d: type=%d name=%r size=%d off=%d" % (i, e["type"], e["name"], e["size"], e["offset"]))

    if args.stock_check:
        rebuilt = rebuild(stock, None if False else None) if False else None
        rec = [e for e in stock["entries"] if e["type"] == RAMDISK_TYPE_RECOVERY][0]
        rec_data = stock["vram"][rec["offset"]:rec["offset"] + rec["size"]]
        rebuilt = rebuild(stock, rec_data)
        ok = rebuilt == stock_raw[:orig_size]
        print("stock-check: rebuilt %d bytes, equal=%s" % (len(rebuilt), ok))
        sys.exit(0 if ok else 1)

    if args.recovery_ramdisk:
        rec_frag = open(args.recovery_ramdisk, "rb").read()
    elif args.recovery_root:
        cpio = pack_cpio(args.recovery_root)
        print("packed recovery root: cpio=%d bytes" % len(cpio))
        rec_frag = lz4_legacy_compress(cpio, args.lz4_cli)
        print("compressed (lz4 legacy): %d bytes" % len(rec_frag))
    else:
        raise SystemExit("need --recovery-root or --recovery-ramdisk (or --stock-check)")

    if not args.out:
        raise SystemExit("need --out")

    out_img = rebuild(stock, rec_frag)
    unsigned = args.out + ".unsigned"
    with open(unsigned, "wb") as fp:
        fp.write(out_img)
    print("unsigned vendor_boot: %d bytes -> %s" % (len(out_img), unsigned))

    if args.avbtool:
        import shutil
        shutil.copyfile(unsigned, args.out)
        # stock footer was created with algorithm NONE (hash only)
        cmd = [sys.executable, args.avbtool, "add_hash_footer",
               "--image", args.out,
               "--partition_size", str(67108864),
               "--partition_name", "vendor_boot",
               "--algorithm", "NONE"]
        print("running:", " ".join(cmd))
        subprocess.check_call(cmd)
        print("AVB footer added ->", args.out)
    else:
        print("NOTE: no --avbtool given. Output is UNSIGNED (%s)." % unsigned)
        print("      On unlocked LK this usually still boots; or run avbtool add_hash_footer yourself:")
        print("      avbtool add_hash_footer --image %s --partition_size 67108864 --partition_name vendor_boot --algorithm NONE" % unsigned)


if __name__ == "__main__":
    main()
