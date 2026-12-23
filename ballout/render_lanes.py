"""Draw the byte lane map: every DQ group of a part in its own colour, grey where no DRAM byte fits."""
from collections import defaultdict
from itertools import cycle
from pathlib import Path
from typing import Any

from matplotlib.patches import Polygon

from .model import Board
from .render import MARKER, PALETTE, UNUSED, Look, draw_legend, label_spot, new_map, region, save_map, unused_kind

NO_BYTE = "#adb5bd"
SPARE: Look = dict(s=30, marker="o", linewidths=1.2, facecolors="white")


def draw_lanes(board: Board, rows: list[dict[str, Any]], path: Path) -> None:
    """`rows` come from lanes.lane_table(). Balls outside those lanes are drawn as on any ball map."""
    package = board.package
    fig, ax = new_map(package, "Byte lanes (DQ groups). Grey: no DRAM byte fits")
    looks: dict[str, list[Look]] = defaultdict(list)

    def ball(name: str, kind: str, look: Look) -> None:
        pin = package.by_ball[name]
        ax.scatter(pin.col, pin.row, zorder=3, **look)
        if look not in looks[kind]:
            looks[kind].append(look)

    in_lanes = set()
    labels: list[tuple[float, float, float, float]] = []
    busy = [(package.by_ball[name].col, package.by_ball[name].row, 2) for row in rows for name in row["dqs"]]
    palette = cycle(PALETTE)
    for row in rows:
        fits = row["byte"].startswith("yes")
        colour = next(palette) if fits else NO_BYTE
        for role in ("dqs", "dm", "dq"):
            for name in row[role]:
                ball(name, role, dict(s=80, c=colour, marker=MARKER[role], edgecolors="black", linewidths=0.4))
        for name in row["spare"]:
            kind = unused_kind(package.by_ball[name])
            ball(name, kind, UNUSED["vref"][1] if kind == "vref" else SPARE | dict(edgecolors=colour))
        names = [name for role in ("dqs", "dm", "dq", "spare") for name in row[role]]
        in_lanes.update(names)

        pins = [package.by_ball[name] for name in names]
        ax.add_patch(Polygon(region(pins), closed=True, fc=colour, ec=colour, alpha=0.16, lw=1.8,
                             ls="-" if fits else "--", zorder=1))
        text = "\n".join([row["lane"], *row["used_by"]])
        x, y = label_spot(pins, busy, labels, text, package)
        ax.text(x, y, text, fontsize=8, weight="bold", ha="center", va="center", zorder=6,
                bbox=dict(boxstyle="round,pad=0.12", fc="white", ec=colour, alpha=0.92, lw=1))

    for pin in package.pins:
        if pin.ball not in in_lanes:
            kind = unused_kind(pin)
            ball(pin.ball, kind, UNUSED[kind][1])
    draw_legend(ax, looks, [])
    save_map(fig, path)
