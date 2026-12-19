"""Extract source .py from a PyInstaller exe we own, to see how it moves the mouse.  Stdlib only."""
import os
import struct
import sys
import zlib


def extract(exe_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    data = open(exe_path, 'rb').read()
    magic = b'MEI\x0c\x0b\x0a\x0b\x0e'
    cookie = data.rfind(magic)
    if cookie < 0:
        print("no PyInstaller cookie")
        return
    length_of_package, toc_pos, toc_len, py_ver = struct.unpack('!4i', data[cookie + 8:cookie + 24])
    pkg_start = cookie + 24 + 64 - length_of_package
    pkg_base = pkg_start
    print(f"py{py_ver} package starts at {pkg_base}, toc at +{toc_pos}, toc {toc_len} bytes")
    toc = data[pkg_base + toc_pos: pkg_base + toc_pos + toc_len]
    entries = []
    p = 0
    while p < len(toc):
        (entry_size,) = struct.unpack('!i', toc[p:p + 4])
        if entry_size <= 0:
            break
        entry_pos, data_size, raw_size, is_cmprs, typ = struct.unpack('!iiiBc', toc[p + 4:p + 18])
        name = toc[p + 18:p + entry_size].rstrip(b'\x00').decode('utf-8', 'replace')
        entries.append((name, typ.decode('ascii', 'replace'), entry_pos, data_size, raw_size, is_cmprs))
        p += entry_size
    print(f"{len(entries)} entries in archive")
    want = ('s', 'm', 'M')          # script, module, package
    for name, typ, pos, dsize, rsize, cmprs in entries:
        if typ not in want:
            continue
        blob = data[pkg_base + pos: pkg_base + pos + dsize]
        if cmprs:
            try:
                blob = zlib.decompress(blob)
            except Exception as ex:
                print(f"! {name}: {ex}")
                continue
        safe = name.replace('/', os.sep).replace('..', '_')
        out = os.path.join(out_dir, safe + '.pyc')
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, 'wb') as f:
            # PyInstaller strips the pyc header; add a minimal one for python 3
            f.write(b'o\r\r\n' + b'\x00' * 12)
            f.write(blob)
        if name in ('R6Recoil', 'main', '__main__', 'recoil'):
            print(f"-> wrote {out} (looks like entry)")
    print("done, entries written to", out_dir)


if __name__ == '__main__':
    extract(sys.argv[1], sys.argv[2])
