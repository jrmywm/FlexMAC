#!/usr/bin/env python3
"""Render a logic-analyzer style figure from a real VCD of the two-lane INT8 engine.

Every value drawn comes from the VCD. Signals are sampled at each rising clock edge
(the value just before the edge, the usual logic-analyzer convention). The two
panels are chosen from events in the trace rather than typed-in cycle numbers:
  A: the last load cycles, class 0 beats, and the first committed class score.
  B: the last class score, the RESULT state and the result handshake.
Usage: draw_waveform.py TRACE.vcd --svg OUT.svg --png OUT.png
"""
import argparse
import bisect
import hashlib
import os
import re
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon  # noqa: E402

BG = "#101827"
GRID = "#263348"
TEXT = "#dce5f4"
TEAL = "#5be0b1"
ORANGE = "#ffab70"
MUTED = "#8fa3bf"

DUT = "tb_wave_int8x2.dut"
# key: (VCD name, kind, row label)
SIGNALS = {
    "clk": (DUT + ".clk", "bit", "clk"),
    "pixel_valid": (DUT + ".pixel_valid", "bit", "pixel_valid"),
    "pixel_ready": (DUT + ".pixel_ready", "bit", "pixel_ready"),
    "op0": (DUT + ".quant8_low", "int8", "lane0 feature"),
    "op1": (DUT + ".quant8_high", "int8", "lane1 feature"),
    "prod0": (DUT + ".fixed_pair.core.lane0.product", "int16", "lane0 product"),
    "prod1": (DUT + ".fixed_pair.core.lane1.product", "int16", "lane1 product"),
    "acc": (DUT + ".accumulator", "int32", "accumulator"),
    "commit": (DUT + ".score_commit", "bit", "score_commit"),
    "rvalid": (DUT + ".result_valid", "bit", "result_valid"),
    "rready": (DUT + ".result_ready", "bit", "result_ready"),
    "rclass": (DUT + ".result_class", "uint4", "result_class"),
    "state": (DUT + ".state", "uint3", "state"),
}
ROWS = ["clk", "pixel_valid", "pixel_ready", "op0", "op1", "prod0", "prod1",
        "acc", "commit", "rvalid", "rready", "rclass"]
STATE_EVAL8 = 4
WIDTH = 1400
PLOT_X0 = 170
ROW_H = 30
WINDOW = 20


def parse_vcd(path):
    """Return {key: (change times in ps, raw value strings)} for the watched signals."""
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        lines = fh.read().split("\n")
    ids = {}
    scope = []
    i = 0
    while i < len(lines):
        tok = lines[i].split()
        if tok[:1] == ["$scope"]:
            scope.append(tok[2])
        elif tok[:1] == ["$upscope"]:
            scope.pop()
        elif tok[:1] == ["$var"]:
            ids.setdefault(tok[3], []).append(".".join(scope + [tok[4]]))
        elif tok[:1] == ["$enddefinitions"]:
            i += 1
            break
        i += 1
    wanted = {v[0]: k for k, v in SIGNALS.items()}
    series = {}
    now = 0
    for line in lines[i:]:
        if not line:
            continue
        if line[0] == "#":
            now = int(line[1:])
            continue
        if line[0] in "bB":
            parts = line[1:].split()
            if len(parts) != 2:
                continue
            val, code = parts
        elif line[0] in "01xzXZ":
            val, code = line[0], line[1:]
        else:
            continue
        for full in ids.get(code, []):
            if full in wanted:
                times, vals = series.setdefault(wanted[full], ([], []))
                times.append(now)
                vals.append(val)
    missing = [SIGNALS[k][0] for k in SIGNALS if k not in series]
    if missing:
        raise SystemExit("signals not found in VCD: " + ", ".join(missing))
    return series


def to_int(bits, kind):
    """Integer value of a raw VCD string, or None when it holds x or z."""
    if bits is None or any(ch in "xzXZ" for ch in bits):
        return None
    if kind == "bit":
        return int(bits)
    v = int(bits, 2)
    if kind == "int8" and v & 0x80:
        v -= 1 << 8
    elif kind == "int16" and v & 0x8000:
        v -= 1 << 16
    elif kind == "int32" and v & (1 << 31):
        v -= 1 << 32
    return v


def sample_edges(series, edge_times):
    """Raw value of each signal just before each rising edge (changes at the edge excluded)."""
    out = {}
    for key, (times, vals) in series.items():
        row = []
        for t in edge_times:
            idx = bisect.bisect_left(times, t)
            row.append(vals[idx - 1] if idx > 0 else "x")
        out[key] = row
    return out


def display_text(key, raw):
    value = to_int(raw, SIGNALS[key][1])
    return "x" if value is None else str(value)


def runs(raws):
    """Merge consecutive equal samples into (start, end, raw) runs."""
    out, start = [], 0
    for n in range(1, len(raws) + 1):
        if n == len(raws) or raws[n] != raws[start]:
            out.append((start, n, raws[start]))
            start = n
    return out


def draw_panel(ax, samples, cycles, top, title, x0, cw, annotations):
    """Draw one panel with its title at pixel y `top`. Returns (next free y, skipped values)."""
    ax.text(16, top, title, color=TEXT, fontsize=13, family="sans-serif", weight="bold",
            va="baseline")
    tick_y = top + 24
    rows_top = tick_y + 10
    rows_bottom = rows_top + ROW_H * len(ROWS)
    span = cw * len(cycles)
    for n in range(len(cycles) + 1):
        xg = x0 + n * cw
        ax.plot([xg, xg], [rows_top, rows_bottom], color=GRID, lw=0.8, zorder=0)
    for n in range(0, len(cycles), 4):
        ax.text(x0 + n * cw + cw / 2, tick_y, str(cycles[n]), color=MUTED, fontsize=9,
                family="monospace", ha="center", va="baseline")
    skipped = []
    for r, key in enumerate(ROWS):
        yc = rows_top + ROW_H * r + ROW_H / 2
        kind, label = SIGNALS[key][1], SIGNALS[key][2]
        ax.text(16, yc, label, color=TEXT, fontsize=12, family="sans-serif", va="center")
        raws = [samples[key][k] for k in cycles]
        if key == "clk":
            # Values are sampled at rising edges, so the sampled clock is always 1.
            # Draw the clock itself: high for the first half of each cycle.
            hi, lo = yc - 9, yc + 9
            for n in range(len(cycles)):
                xa, xm, xb = x0 + n * cw, x0 + (n + 0.5) * cw, x0 + (n + 1) * cw
                ax.plot([xa, xa, xm, xm, xb], [lo, hi, hi, lo, lo], color=MUTED, lw=1.2)
            continue
        if kind == "bit":
            color = ORANGE if key in ("rvalid", "rready") else TEAL
            hi, lo = yc - 9, yc + 9
            levels = []
            for v in raws:
                b = to_int(v, "bit")
                levels.append(yc if b is None else (hi if b else lo))
            for n in range(len(cycles)):
                xa, xb = x0 + n * cw, x0 + (n + 1) * cw
                ax.plot([xa, xb], [levels[n], levels[n]], color=color, lw=1.6,
                        solid_capstyle="butt")
                if n + 1 < len(cycles) and levels[n + 1] != levels[n]:
                    ax.plot([xb, xb], [levels[n], levels[n + 1]], color=color, lw=1.6)
            continue
        color = ORANGE if key == "rclass" else TEAL
        hi, lo = yc - 11, yc + 11
        slant = 5
        for start, end, raw in runs(raws):
            xa, xb = x0 + start * cw, x0 + end * cw
            ax.add_patch(Polygon([(xa, yc), (xa + slant, hi), (xb - slant, hi), (xb, yc),
                                  (xb - slant, lo), (xa + slant, lo)], closed=True,
                                 fill=False, edgecolor=color, lw=1.3))
            text = display_text(key, raw)
            # Largest font that fits inside the segment; otherwise report it as skipped.
            for size in (10, 9, 8, 7):
                if len(text) * size * 0.6 * 100 / 72 + 4 <= (xb - xa) - 2 * slant:
                    ax.text((xa + xb) / 2, yc, text, color=TEXT, fontsize=size,
                            family="monospace", ha="center", va="center")
                    break
            else:
                skipped.append("%s=%s@%d" % (label, text, cycles[start]))
    for col, text, dy in annotations:
        # Right-align near the panel's right edge so the note stays inside the figure.
        if col >= len(cycles) - 6:
            ax.text(x0 + (col + 1) * cw - 2, rows_bottom + 6 + dy, text, color=ORANGE,
                    fontsize=10, family="monospace", ha="right", va="top")
        else:
            ax.text(x0 + col * cw + 2, rows_bottom + 6 + dy, text, color=ORANGE,
                    fontsize=10, family="monospace", ha="left", va="top")
    return rows_bottom + 24, skipped


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vcd")
    ap.add_argument("--svg", required=True)
    ap.add_argument("--png", required=True)
    args = ap.parse_args()

    with open(args.vcd, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    series = parse_vcd(args.vcd)

    clk_t, clk_v = series["clk"]
    edges = [t for n, (t, v) in enumerate(zip(clk_t, clk_v))
             if v == "1" and n > 0 and clk_v[n - 1] == "0"]
    samples = sample_edges(series, edges)
    ncyc = len(edges)

    def first(pred):
        return next(k for k in range(ncyc) if pred(k))

    first_eval8 = first(lambda k: to_int(samples["state"][k], "uint3") == STATE_EVAL8)
    first_commit = first(lambda k: to_int(samples["commit"][k], "bit") == 1)
    first_rvalid = first(lambda k: to_int(samples["rvalid"][k], "bit") == 1)
    result_class = to_int(samples["rclass"][first_rvalid], "uint4")

    # Each panel shows WINDOW cycles, wide enough for every value to be printed.
    panels = [
        (list(range(first_eval8 - 8, first_eval8 - 8 + WINDOW)),
         "A. input handshake ends, class 0 starts (state EVAL8)",
         [(8, "EVAL8 begins", 0)]),
        (list(range(first_commit - WINDOW + 1, first_commit + 1)),
         "B. class 0 beats and its first committed score",
         [(WINDOW - 1, "score_commit: class 0", 0)]),
        (list(range(first_rvalid - 16, ncyc)),
         "C. last class score, RESULT state and the result handshake",
         [(first_rvalid - (first_rvalid - 16), "result_valid, class %d" % result_class, 0)]),
    ]
    cw = (WIDTH - PLOT_X0 - 30) / WINDOW
    x0 = PLOT_X0

    height = 124 + 432 * len(panels) + 40
    fig = plt.figure(figsize=(WIDTH / 100, height / 100), dpi=100, facecolor=BG)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(height, 0)
    ax.axis("off")

    ax.text(20, 36, "FlexMAC two-lane INT8: real simulation", color=TEXT, fontsize=20,
            family="sans-serif", weight="bold", va="baseline")
    ax.text(20, 62, "Source: %s | SHA256 %s | one calibration image, result class %d"
            % (os.path.basename(args.vcd), digest[:16], result_class),
            color=TEXT, fontsize=12, family="monospace", va="baseline")
    ax.text(20, 84, "flexmac_adaptive with FORCE_INT8=1, INT8_LANES=2; values sampled at each "
            "rising clock edge", color=MUTED, fontsize=11, family="monospace", va="baseline")

    skipped = []
    y = 124
    windows = []
    for cycles, title, notes in panels:
        y, sk = draw_panel(ax, samples, cycles, y, title, x0, cw, notes)
        skipped += sk
        windows.append((cycles[0], cycles[-1]))
        y += 14
    ax.text(16, y, "Panels show cycles %d-%d, %d-%d and %d-%d. Lane products are signed 16-bit; "
            "the accumulator is signed 32-bit. Values come from the VCD."
            % (windows[0] + windows[1] + windows[2]),
            color=MUTED, fontsize=10, family="monospace", va="top")
    if skipped:
        print("values too wide for their cycle, not drawn:", " ".join(skipped))

    plt.rcParams["svg.fonttype"] = "none"
    fig.savefig(args.png, dpi=100, facecolor=BG)
    fig.savefig(args.svg, facecolor=BG, format="svg")
    plt.close(fig)
    # Give the SVG the same 1400 px width as the PNG; the viewBox is kept, so it scales.
    with open(args.svg, "r", encoding="utf-8") as fh:
        svg = fh.read()
    svg = re.sub(r'width="[\d.]+pt" height="[\d.]+pt"',
                 'width="%dpx" height="%dpx"' % (WIDTH, height), svg, count=1)
    with open(args.svg, "w", encoding="utf-8") as fh:
        fh.write(svg)
    print("edges=%d eval8=%d commit=%d rvalid=%d class=%d sha256=%s"
          % (ncyc, first_eval8, first_commit, first_rvalid, result_class, digest[:16]))
    print("windows " + ", ".join("%d-%d" % w for w in windows))


if __name__ == "__main__":
    sys.exit(main())
