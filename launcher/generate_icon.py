"""Generate multi-resolution NYX crimson constellation icon (.ico) using stdlib only."""

import math
import struct
import zlib
from pathlib import Path

SIZES = [16, 32, 48, 64, 128, 256]


def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    body = chunk_type + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def encode_png(size: int, pixels: bytes) -> bytes:
    rows = []
    stride = size * 4
    for y in range(size):
        rows.append(b"\x00" + pixels[y * stride : (y + 1) * stride])
    raw = b"".join(rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(raw, 9))
        + png_chunk(b"IEND", b"")
    )


def ellipse_dist(px: float, py: float, rx: float, ry: float, angle: float) -> float:
    c = math.cos(angle)
    s = math.sin(angle)
    xr = px * c + py * s
    yr = -px * s + py * c
    # Approximate geometric distance to ellipse boundary.
    nx = xr / rx
    ny = yr / ry
    k = math.hypot(nx, ny)
    if k < 1e-6:
        return min(rx, ry)
    grad = math.hypot(nx / rx, ny / ry)
    return abs(k - 1.0) / max(grad, 1e-6)


def rounded_rect_sdf(px: float, py: float, half: float, radius: float) -> float:
    qx = abs(px) - (half - radius)
    qy = abs(py) - (half - radius)
    return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - radius


def render(size: int) -> bytes:
    out = bytearray(size * size * 4)
    ang1 = math.radians(38.0)
    ang2 = math.radians(-38.0)
    aa = 1.6 / size
    ring_w = max(0.024, 1.35 / size)
    thin_w = max(0.017, 1.0 / size)

    # Small star nodes around the orbital shell.
    nodes = [
        (0.0, -0.62, 0.048),
        (0.56, -0.22, 0.042),
        (-0.56, 0.22, 0.042),
        (0.42, 0.48, 0.036),
        (-0.44, -0.44, 0.038),
        (0.0, 0.62, 0.034),
    ]

    for y in range(size):
        ny = (y + 0.5) / size * 2.0 - 1.0
        for x in range(size):
            nx = (x + 0.5) / size * 2.0 - 1.0
            sdf = rounded_rect_sdf(nx, ny, 0.96, 0.46)
            alpha_mask = max(0.0, min(1.0, 0.5 - sdf / aa))
            if alpha_mask <= 0.0:
                continue

            # Dark obsidian base with deep wine-crimson radial glow.
            rad = math.hypot(nx, ny + 0.06)
            bg_glow = math.exp(-rad * rad * 2.6)
            r = 5.0 + 38.0 * bg_glow
            g = 1.0 + 5.0 * bg_glow
            b = 3.0 + 10.0 * bg_glow

            # Subtle inner border highlight on rounded square.
            border = math.exp(-((sdf + 0.025) / 0.022) ** 2)
            r += border * 42.0
            g += border * 9.0
            b += border * 14.0

            # Outer circle ring + 3 rotated orbital ellipses (NYX//CORE motif).
            d_circ = abs(math.hypot(nx, ny) - 0.62)
            d_e1 = ellipse_dist(nx, ny, 0.70, 0.30, ang1)
            d_e2 = ellipse_dist(nx, ny, 0.70, 0.30, ang2)
            d_e3 = ellipse_dist(nx, ny, 0.42, 0.66, math.radians(4.0))

            g_circ = math.exp(-(d_circ / thin_w) ** 2) * 0.58 + math.exp(-(d_circ / (thin_w * 3.2)) ** 2) * 0.14
            g_e1 = math.exp(-(d_e1 / ring_w) ** 2) * 0.98 + math.exp(-(d_e1 / (ring_w * 2.9)) ** 2) * 0.24
            g_e2 = math.exp(-(d_e2 / ring_w) ** 2) * 0.92 + math.exp(-(d_e2 / (ring_w * 2.9)) ** 2) * 0.22
            g_e3 = math.exp(-(d_e3 / thin_w) ** 2) * 0.62 + math.exp(-(d_e3 / (thin_w * 2.8)) ** 2) * 0.16

            energy = g_circ + g_e1 + g_e2 + g_e3
            r += energy * 238.0
            g += energy * 46.0 + max(0.0, energy - 1.1) * 90.0
            b += energy * 64.0 + max(0.0, energy - 1.2) * 70.0

            # Core bright ember-white node.
            dc = math.hypot(nx, ny)
            core_halo = math.exp(-(dc / 0.28) ** 2) * 0.75
            core_hot = math.exp(-(dc / 0.115) ** 2)
            r += core_halo * 255.0 + core_hot * 255.0
            g += core_halo * 72.0 + core_hot * 235.0
            b += core_halo * 60.0 + core_hot * 220.0

            # Orbital star nodes.
            for sx, sy, sr in nodes:
                dn = math.hypot(nx - sx, ny - sy)
                dot = math.exp(-(dn / sr) ** 2)
                r += dot * 255.0
                g += dot * 135.0
                b += dot * 130.0

            # Mild tone compression so bright intersections look silky, not clipped flat.
            r = min(255.0, r)
            g = min(255.0, g)
            b = min(255.0, b)
            idx = (y * size + x) * 4
            out[idx] = int(r)
            out[idx + 1] = int(g)
            out[idx + 2] = int(b)
            out[idx + 3] = int(alpha_mask * 255.0)
    return bytes(out)


def write_ico(path: Path) -> None:
    pngs = [(s, encode_png(s, render(s))) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries = []
    blobs = []
    for size, data in pngs:
        w = 0 if size >= 256 else size
        h = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(data), offset))
        blobs.append(data)
        offset += len(data)
    path.write_bytes(header + b"".join(entries) + b"".join(blobs))


if __name__ == "__main__":
    dest = Path(__file__).with_name("nyx.ico")
    write_ico(dest)
    print(f"Wrote {dest} ({dest.stat().st_size} bytes)")
