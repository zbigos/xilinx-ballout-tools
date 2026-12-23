"""Draw the ball map: top view, one marker per ball, a region per signal group, a capsule per differential pair."""
import math
from collections import defaultdict
from itertools import cycle
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from matplotlib.legend_handler import HandlerTuple
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Polygon

from .model import Board, Design, Signal
from .package import Package, Pin

plt.switch_backend("Agg")         # files only, no display needed

Point = tuple[float, float]
Look = dict[str, Any]              # keyword arguments for matplotlib

PALETTE = ["#1c7ed6", "#2f9e44", "#7048e8", "#d6336c", "#0c8599", "#a16207", "#4dabf7", "#74b816", "#c2255c", "#495057",
           "#e67700", "#087f5b", "#862e9c", "#845ef7"]
ADDR, SYSCLK, CONFIG, GT, POWER = "#e8590c", "#212529", "#ae3ec9", "#9c36b5", "#f08c00"
LEGEND_COLOURS = 3
MARKER = {"dq": "o", "dqs": "D", "dm": "s", "addr": "^", "ck": "*", "sysclk": "*", "clock": "*", "refclk": "*",
          "gt": "h", "data": "o", "gpio": "p", "config": "P", "strap": "P"}
LABEL = {"dq": "DQ", "dqs": "DQS", "dm": "DM", "addr": "address/command", "ck": "DRAM CK (out)",
         "sysclk": "DRAM system clock (in)", "clock": "clock", "refclk": "GT reference clock", "gt": "GT lane",
         "data": "SERDES lane", "gpio": "plain I/O", "config": "config flash", "strap": "config strap"}
# Balls without a signal: (label, look)
UNUSED: dict[str, tuple[str, Look]] = {
    "vref": ("VREF ball", dict(s=60, c="white", edgecolors="red", marker="X")),
    "io": ("free I/O", dict(s=50, facecolors="white", edgecolors="#555555")),
    "gtfree": ("free GT", dict(s=50, facecolors="white", edgecolors=GT, marker="h")),
    "pwr": ("power", dict(s=22, c=POWER)),
    "gnd": ("GND", dict(s=18, c="#cccccc")),
    "other": ("config / other", dict(s=30, c="#495057", marker="x", linewidths=1)),
}
SCATTERED = {"config", "strap", "gpio", "clock"}      # groups of only these roles get no region


def draw(design: Design, board: Board, path: Path, pairs: bool = True) -> None:
    colours = _colours(design)
    fig, ax = new_map(design.package, design.title or design.package.name)
    looks = _draw_balls(ax, board, colours)
    pair_colours = _draw_pairs(ax, board, colours) if pairs else []
    _draw_groups(ax, design, board, colours)
    draw_legend(ax, looks, pair_colours)
    save_map(fig, path.with_suffix(".png"), path.with_suffix(".pdf"))


def new_map(package: Package, title: str) -> tuple[Figure, Axes]:
    """An empty top view of the package, with the bank and quad numbers in the background."""
    size = 0.5 * max(package.cols, package.rows) + 1
    fig, ax = plt.subplots(figsize=(size, size))
    ax.set(xlim=(0, package.cols + 1), ylim=(package.rows + 1, 0), aspect="equal",
           xticks=range(1, package.cols + 1), yticks=range(1, package.rows + 1))
    ax.set_yticklabels(package.row_names)
    ax.tick_params(labelsize=8)
    ax.grid(alpha=0.15)
    ax.set_title(f"{title}\n{package.name}, top view", fontsize=11, pad=10)
    for bank, pins in package.io_banks.items():
        _watermark(ax, bank, pins)
    for quad, contents in package.gt.items():
        _watermark(ax, quad, [p for channel in contents.channels.values() for p in channel.values()])
    return fig, ax


def save_map(fig: Figure, *paths: Path) -> None:
    for path in paths:
        fig.savefig(path, dpi=110, bbox_inches="tight")
    plt.close(fig)


def _group(signal: Signal) -> str:
    return signal.group or signal.block


def _colours(design: Design) -> dict[str, str]:
    """Colour per group: address and CK orange, system clock black, config purple, the rest from the palette."""
    fixed = {"addr": ADDR, "ck": ADDR, "sysclk": SYSCLK, "config": CONFIG, "strap": CONFIG}
    out, palette = {}, cycle(PALETTE)
    for s in design.signals().values():
        if _group(s) not in out:
            out[_group(s)] = fixed.get(s.role) or next(palette)
    return out


def _draw_balls(ax: Axes, board: Board, colours: dict[str, str]) -> dict[str, list[Look]]:
    """One marker per ball. Returns {kind of ball: every distinct look it was drawn with}, for the legend."""
    looks: dict[str, list[Look]] = defaultdict(list)
    for p in board.package.pins:
        if s := board.signal_at.get(p.ball):
            kind = s.role
            look: Look = dict(s=170 if MARKER[kind] == "*" else 80, c=colours[_group(s)], marker=MARKER[kind],
                        edgecolors="black", linewidths=0.4)
        else:
            kind = unused_kind(p)
            look = UNUSED[kind][1]
        ax.scatter(p.col, p.row, zorder=3 if s else 2, **look)
        if look not in looks[kind]:
            looks[kind].append(look)
    return looks


def unused_kind(pin: Pin) -> str:
    if pin.is_vref:
        return "vref"
    if pin.is_io:
        return "io"
    if pin.is_gt:
        return "gtfree"
    if pin.func == "GND":
        return "gnd"
    if pin.func.startswith(("VCC", "MGTAV", "MGTVCC")):
        return "pwr"
    return "other"


def _watermark(ax: Axes, text: object, pins: list[Pin]) -> None:
    x, y = centre(pins)
    ax.text(x, y + 0.6, str(text), fontsize=20, weight="bold", ha="center", va="center", alpha=0.2, zorder=4)


def centre(pins: list[Pin]) -> Point:
    return sum(p.col for p in pins) / len(pins), sum(p.row for p in pins) / len(pins)


def _pairs(board: Board) -> list[tuple[Pin, Pin, Signal]]:
    """[(P pin, N pin, Signal)] for every placed differential pair."""
    return [(p, n, s) for s, p in board.placed() if s.pol == "P" and (n := board.pin(s.mate))]


def _pair_style(colour: str) -> Look:
    return dict(fc=to_rgba(colour, 0.38), ec=colour, lw=1.6)


def _draw_pairs(ax: Axes, board: Board, colours: dict[str, str]) -> list[str]:
    """A capsule around each differential pair. Returns the colours used."""
    used = []
    for p, n, s in _pairs(board):
        colour = colours[_group(s)]
        ax.add_patch(Polygon(region([p, n], r=0.36), closed=True, zorder=2.5, **_pair_style(colour)))
        if colour not in used:
            used.append(colour)
    return used


def _draw_groups(ax: Axes, design: Design, board: Board, colours: dict[str, str]) -> None:
    """A region and a label for every group of balls that belong together."""
    captions = {b.name: b.caption for b in design.blocks}
    groups = defaultdict(list)
    for p in design.package.pins:
        if s := board.signal_at.get(p.ball):
            groups[_group(s)].append((s.role, p))
    # what a label should not cover, clocks least of all
    busy = [(p.col, p.row, 12 if MARKER[role] == "*" else 2) for members in groups.values() for role, p in members]
    labels: list[tuple[float, float, float, float]] = []
    for group, members in groups.items():
        roles, pins = {role for role, _ in members}, [p for _, p in members]
        if roles <= SCATTERED:
            continue
        colour, is_addr = colours[group], "addr" in roles
        if roles != {"sysclk"}:                       # one pair: the label is enough
            ax.add_patch(Polygon(region(pins), closed=True, fc=colour, ec=colour, alpha=0.07 if is_addr else 0.14,
                                 lw=1.8, ls="--" if is_addr else "-", zorder=1))
        text = group.replace(" ", "\n", 1)
        if captions.get(group):
            text += f"\n{captions[group]}"
        x, y = label_spot(pins, busy, labels, text, design.package)
        cx, cy = centre(pins)
        ax.plot([x, cx], [y, cy], color=colour, lw=1, zorder=5)
        ax.text(x, y, text, fontsize=9, weight="bold", ha="center", va="center", zorder=6,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec=colour, alpha=0.92, lw=1))


def region(pins: list[Pin], r: float = 0.48) -> list[Point]:
    """Outline around circles of radius r on these balls."""
    circle = [(r * math.cos(t * math.pi / 8), r * math.sin(t * math.pi / 8)) for t in range(16)]
    return _hull([(p.col + dx, p.row + dy) for p in pins for dx, dy in circle])


def _hull(points: list[Point]) -> list[Point]:
    """Convex hull (Andrew's monotone chain)."""
    points = sorted(set(points))
    return _half_hull(points) + _half_hull(points[::-1])


def _half_hull(points: list[Point]) -> list[Point]:
    out: list[Point] = []
    for x, y in points:
        while len(out) > 1:
            (x0, y0), (x1, y1) = out[-2:]
            if (x1 - x0) * (y - y0) > (y1 - y0) * (x - x0):
                break
            out.pop()
        out.append((x, y))
    return out[:-1]


def label_spot(pins: list[Pin], busy: list[tuple[int, int, int]], labels: list[tuple[float, float, float, float]],
                text: str, package: Package) -> Point:
    """Position near the group that covers few assigned balls, no clocks and no other label. Adds itself to labels."""
    cx, cy = centre(pins)
    lines = text.split("\n")
    w, h = 0.085 * max(map(len, lines)) + 0.1, 0.2 * len(lines) + 0.05      # half size, in balls

    def cost(spot: Point) -> float:
        x, y = spot
        covered = sum(weight for a, b, weight in busy if abs(x - a) < w + 0.2 and abs(y - b) < h + 0.2)
        clashes = sum(abs(x - a) < w + ow + 0.1 and abs(y - b) < h + oh + 0.1 for a, b, ow, oh in labels)
        return covered + 50 * clashes + 1.2 * math.hypot(x - cx, y - cy)

    offsets = [i / 4 for i in range(-28, 29)]
    xs = [cx + d for d in offsets if w < cx + d < package.cols + 1 - w]
    ys = [cy + d for d in offsets if h < cy + d < package.rows + 1 - h]
    x, y = min(((x, y) for x in xs for y in ys), key=cost)
    labels.append((x, y, w, h))
    return x, y


def draw_legend(ax: Axes, looks: dict[str, list[Look]], pair_colours: list[str]) -> None:
    """Shape is the kind of signal, colour the group: show each kind in up to LEGEND_COLOURS of its colours."""
    names = LABEL | {kind: label for kind, (label, _) in UNUSED.items()}
    handles: list[tuple[Any, ...]] = []
    labels: list[str] = []
    for kind in [*MARKER, *UNUSED]:
        if kind in looks:
            handles.append(tuple(_legend_marker(look) for look in looks[kind][:LEGEND_COLOURS]))
            labels.append(names[kind])
    if pair_colours:
        handles.append(tuple(Patch(**_pair_style(colour)) for colour in pair_colours[:LEGEND_COLOURS]))
        labels.append("differential pair")
    ax.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.03), ncol=5, frameon=False, fontsize=9,
              handlelength=3.4, handler_map={tuple: HandlerTuple(ndivide=None, pad=0.3)})


def _legend_marker(look: Look) -> Line2D:
    face = look.get("facecolors") or look["c"]
    return Line2D([], [], ls="", marker=look.get("marker", "o"), markersize=min(look["s"], 110) ** 0.5,
                  markerfacecolor=face, markeredgecolor=look.get("edgecolors", face),
                  markeredgewidth=0.4 if "linewidths" in look else 1)
