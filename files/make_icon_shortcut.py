"""Ek baar chalao: icon (ledger.ico) banata hai + Desktop aur is folder mein 'Daily Ledger' shortcut.
Koi extra install nahi chahiye.   python make_icon_shortcut.py"""
import os
import struct
import subprocess
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ICO = os.path.join(HERE, "ledger.ico")


def inside(x, y, x0, y0, x1, y1, r):
    if x < x0 or x > x1 or y < y0 or y > y1:
        return False
    cx, cy = min(max(x, x0 + r), x1 - r), min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def color_at(x, y):  # 256x256 canvas
    if not inside(x, y, 8, 8, 248, 248, 52):
        return None
    c = (14, 42, 56)  # navy
    if inside(x, y, 56, 40, 200, 216, 14):  # page
        c = (15, 123, 95) if y < 80 else (255, 255, 255)
        for ly in (104, 132, 160):
            if ly <= y <= ly + 10 and 76 <= x <= 180:
                c = (203, 213, 225)
        if 184 <= y <= 200:
            if 76 <= x <= 124:
                c = (22, 163, 74)  # credit
            elif 132 <= x <= 180:
                c = (214, 48, 43)  # debit
    return c


def render(size, ss=3):
    k, rows = 256 / (size * ss), []
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            r = g = b = n = 0
            for sy in range(ss):
                for sx in range(ss):
                    c = color_at((px * ss + sx + .5) * k, (py * ss + sy + .5) * k)
                    if c:
                        r += c[0]; g += c[1]; b += c[2]; n += 1
            t = ss * ss
            row += bytes((r // n, g // n, b // n, 255 * n // t) if n else (0, 0, 0, 0))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def build_ico():
    sizes = (256, 64, 48, 32, 16)
    pngs = [render(s) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    for s, p in zip(sizes, pngs):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), off)
        off += len(p)
    with open(ICO, "wb") as f:
        f.write(out + b"".join(pngs))


def make_shortcuts():
    ps = f"""
$sh = New-Object -ComObject WScript.Shell
$targets = @([Environment]::GetFolderPath('Desktop'), '{HERE}')
foreach ($d in $targets) {{
  $s = $sh.CreateShortcut((Join-Path $d 'Daily Ledger.lnk'))
  $s.TargetPath = (Join-Path $env:SystemRoot 'System32\\wscript.exe')
  $s.Arguments = '"{os.path.join(HERE, "DailyLedger.vbs")}"'
  $s.WorkingDirectory = '{HERE}'
  $s.IconLocation = '{ICO}'
  $s.Save()
}}
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


if __name__ == "__main__":
    build_ico()
    print("Icon bana:", ICO)
    if os.name == "nt":
        make_shortcuts()
        print("Shortcut 'Daily Ledger' Desktop aur is folder mein ban gaya.")
