"""Draw the ball map: top view, one marker per ball, a region per signal group, a capsule per differential pair."""
import math
from collections import defaultdict

PALETTE = ["#1c7ed6", "#2f9e44", "#7048e8", "#d6336c", "#0c8599", "#a16207", "#4dabf7", "#74b816", "#c2255c", "#495057",
           "#e67700", "#087f5b", "#862e9c", "#845ef7"]
ADDR, SYSCLK, CONFIG, GT, POWER = "#e8590c", "#212529", "#ae3ec9", "#9c36b5", "#f08c00"
LEGEND_COLOURS = 3
MARKER = {"dq": "o", "dqs": "D", "dm": "s", "addr": "^", "ck": "*", "sysclk": "*", "clock": "*", "refclk": "*",
          "gt": "h", "data": "o", "gpio": "p", "config": "P", "strap": "P"}
LABEL = {"dq": "DQ", "dqs": "DQS", "dm": "DM", "addr": "address/command", "ck": "DRAM CK (out)", "sysclk": "DRAM system clock (in)",
         "clock": "clock", "refclk": "GT reference clock", "gt": "GT lane", "data": "SERDES lane", "gpio": "plain I/O",
         "config": "config flash", "strap": "config strap"}


def _hull(points):
    points = sorted(set(points))
    def half(pts):
        out = []
        for q in pts:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (q[1] - out[-2][1])
                                    <= (out[-1][1] - out[-2][1]) * (q[0] - out[-2][0])): out.pop()
            out.append(q)
        return out[:-1]
    return half(points) + half(points[::-1])


def _region(pins, r=0.48):
    return _hull([(p.col + r * math.cos(t * math.pi / 8), p.row + r * math.sin(t * math.pi / 8)) for p in pins for t in range(16)])


def _pairs(board):
    """[(P pin, N pin, Signal)] for every placed differential pair."""
    return [(board.package.by_ball[ball], board.pin(s.mate), s)
            for ball, s in board.signal_at.items() if s.pol == "P" and s.mate in board.ball_of]


def _colours(design):
    """Colour per group: address and CK orange, system clock black, config purple, the rest from the palette."""
    out, palette = {}, iter(PALETTE * 5)
    for s in design.signals().values():
        g = s.group or s.block
        if g in out: continue
        fixed = {"addr": ADDR, "ck": ADDR, "sysclk": SYSCLK, "config": CONFIG, "strap": CONFIG}
        out[g] = fixed.get(s.role) or next(palette)
    return out


def _label_spot(pins, busy, placed, text, package):
    """Position near the group that covers few assigned balls, no clocks and no other label."""
    cx, cy = sum(p.col for p in pins) / len(pins), sum(p.row for p in pins) / len(pins)
    w, h = 0.085 * max(map(len, text.split("\n"))) + 0.1, 0.2 * (text.count("\n") + 1) + 0.05   # half size, in balls
    def cost(x, y):
        hit = sum(weight for a, b, weight in busy if abs(x - a) < w + 0.2 and abs(y - b) < h + 0.2)
        clash = sum(abs(x - a) < w + ow + 0.1 and abs(y - b) < h + oh + 0.1 for a, b, ow, oh in placed)
        return hit + 50 * clash + 1.2 * math.hypot(x - cx, y - cy)
    xs = [cx + i / 4 for i in range(-28, 29) if w < cx + i / 4 < package.cols + 1 - w]
    ys = [cy + i / 4 for i in range(-28, 29) if h < cy + i / 4 < package.rows + 1 - h]
    x, y = min(((x, y) for x in xs for y in ys), key=lambda q: cost(*q))
    placed.append((x, y, w, h))
    return x, y


def draw(design, board, path, pairs=True):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgba
    from matplotlib.legend_handler import HandlerTuple
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, Polygon

    pk = design.package
    colours, groups, seen = _colours(design), defaultdict(list), {}
    size = 0.5 * max(pk.cols, pk.rows) + 1
    fig, ax = plt.subplots(figsize=(size, size))

    def dot(p, key, label, **kw):
        ax.scatter(p.col, p.row, **kw)
        looks = seen.setdefault(key, (label, []))[1]       # one entry per colour the marker appears in
        if kw not in looks: looks.append(kw)

    for p in pk.pins:
        s = board.signal_at.get(p.ball)
        if s:
            g = s.group or s.block
            groups[g].append(p)
            dot(p, s.role, LABEL[s.role], s=170 if MARKER[s.role] == "*" else 80, c=colours[g], marker=MARKER[s.role],
                edgecolors="black", linewidths=0.4, zorder=3)
        elif p.is_vref: dot(p, "vref", "VREF ball", s=60, c="white", edgecolors="red", marker="X", zorder=2)
        elif p.is_io: dot(p, "io", "free I/O", s=50, facecolors="white", edgecolors="#555555", zorder=2)
        elif p.is_gt: dot(p, "gtfree", "free GT", s=50, facecolors="white", edgecolors=GT, marker="h", zorder=2)
        elif p.func == "GND": dot(p, "gnd", "GND", s=18, c="#cccccc", zorder=2)
        elif p.func.startswith(("VCC", "MGTAV", "MGTVCC")): dot(p, "pwr", "power", s=22, c=POWER, zorder=2)
        else: dot(p, "other", "config / other", s=30, c="#495057", marker="x", linewidths=1, zorder=2)

    for bank, pins in pk.io_banks.items(): _watermark(ax, bank, pins)
    for quad, q in pk.gt.items(): _watermark(ax, quad, [p for c in q["channels"].values() for p in c.values()])
    drawn = _pairs(board) if pairs else []
    for p, n, s in drawn:
        c = colours[s.group or s.block]
        ax.add_patch(Polygon(_region([p, n], r=0.36), closed=True, fc=to_rgba(c, 0.38), ec=c, lw=1.6, zorder=2.5))

    captions = {b.name: b.caption for b in design.blocks}
    busy = [(pin.col, pin.row, 12 if MARKER[board.signal_at[pin.ball].role] == "*" else 2) for pins in groups.values() for pin in pins]
    placed = []
    for g, pins in groups.items():
        roles = {board.signal_at[p.ball].role for p in pins}
        if roles <= {"config", "strap", "gpio", "clock"}: continue      # scattered by nature: no region
        addr = "addr" in roles
        if roles != {"sysclk"}:                       # one pair: the label is enough
            ax.add_patch(Polygon(_region(pins), closed=True, fc=colours[g], alpha=0.07 if addr else 0.14, ec=colours[g],
                                 lw=1.8, ls="--" if addr else "-", zorder=1))
        text = g.replace(" ", "\n", 1) + (f"\n{captions[g]}" if captions.get(g) else "")
        x, y = _label_spot(pins, busy, placed, text, pk)
        cx, cy = sum(p.col for p in pins) / len(pins), sum(p.row for p in pins) / len(pins)
        ax.plot([x, cx], [y, cy], color=colours[g], lw=1, zorder=5)
        ax.text(x, y, text, fontsize=9, weight="bold", ha="center", va="center", zorder=6,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec=colours[g], alpha=0.92, lw=1))

    ax.set(xlim=(0, pk.cols + 1), ylim=(pk.rows + 1, 0), aspect="equal",
           xticks=range(1, pk.cols + 1), yticks=range(1, pk.rows + 1))
    ax.set_yticklabels(pk.row_names)
    ax.tick_params(labelsize=8)
    ax.grid(alpha=0.15)
    ax.set_title(f"{design.title or pk.name}\n{pk.name}, top view", fontsize=11, pad=10)
    order = [*MARKER, "vref", "io", "gtfree", "pwr", "gnd", "other"]
    # shape = kind of signal, colour = group: show each kind in (up to LEGEND_COLOURS of) the colours it has on this map
    handles, labels = [], []
    for key in sorted(seen, key=order.index):
        label, looks = seen[key]
        handles.append(tuple(_legend_marker(Line2D, kw) for kw in looks[:LEGEND_COLOURS]))
        labels.append(label)
    if drawn:
        used = list(dict.fromkeys(colours[s.group or s.block] for *_, s in drawn))
        handles.append(tuple(Patch(fc=to_rgba(c, 0.38), ec=c, lw=1.6) for c in used[:LEGEND_COLOURS]))
        labels.append("differential pair")
    ax.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.03), ncol=5, frameon=False, fontsize=9,
              handlelength=3.4, handler_map={tuple: HandlerTuple(ndivide=None, pad=0.3)})
    for suffix in (".png", ".pdf"): fig.savefig(path.with_suffix(suffix), dpi=110, bbox_inches="tight")
    plt.close(fig)


def _legend_marker(Line2D, kw):
    face = kw.get("facecolors") or kw["c"]
    return Line2D([], [], ls="", marker=kw.get("marker", "o"), markersize=min(kw["s"], 110) ** 0.5,
                  markerfacecolor=face, markeredgecolor=kw.get("edgecolors", face), markeredgewidth=0.4 if "linewidths" in kw else 1)


def _watermark(ax, text, pins):
    ax.text(sum(p.col for p in pins) / len(pins), sum(p.row for p in pins) / len(pins) + 0.6, str(text), fontsize=20,
            weight="bold", ha="center", va="center", alpha=0.2, zorder=4)
