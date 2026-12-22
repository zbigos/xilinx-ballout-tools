"""Load a design spec (YAML). docs/spec.md describes every key."""
from pathlib import Path

import yaml

from .blocks import KINDS
from .model import Design
from .package import Package

DOWNLOADS = "https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files.html"
PARTS = Path(__file__).resolve().parent.parent / "parts"
KEYS = {"title", "part", "package_file", "vcco", "internal_vref", "avoid", "pins", "use_config_pins", "blocks"}


def find_package(part):
    """`xc7a100tfgg484`, or a path to a package file."""
    path = Path(part)
    if path.is_file(): return Package.load(path)
    path = PARTS / f"{part.lower()}pkg.txt"
    if not path.is_file():
        have = ", ".join(sorted(p.name[:-7] for p in PARTS.glob("*pkg.txt")))
        raise ValueError(f"no package file for {part!r} (have: {have}). Download the family's ZIP from {DOWNLOADS} "
                         f"and copy {path.name} into {PARTS}, or point package_file at it")
    return Package.load(path)


def load(path):
    path = Path(path)
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict): raise ValueError(f"{path}: expected a mapping at the top level")
    if unknown := set(raw) - KEYS: raise ValueError(f"{path}: unknown key(s) {sorted(unknown)}; allowed: {sorted(KEYS)}")
    if "package_file" in raw: package = Package.load(path.parent / raw["package_file"])
    elif "part" in raw: package = find_package(raw["part"])
    else: raise ValueError(f"{path}: set part or package_file")
    blocks = []
    for b in raw.get("blocks") or []:
        if b.get("kind") not in KINDS: raise ValueError(f"block kind {b.get('kind')!r}: use one of {sorted(KINDS)}")
        blocks.append(KINDS[b["kind"]](b, package))
    names = [b.name for b in blocks]
    if dup := {n for n in names if names.count(n) > 1}: raise ValueError(f"block name(s) used twice: {sorted(dup)}")
    for b in blocks:
        if (owner := b.opt.get("share_refclk")) and owner not in names:
            raise ValueError(f"{b.name}: share_refclk names an unknown block {owner!r}")
    ports = [s.port for b in blocks for s in b.signals()]
    if dup := {p for p in ports if ports.count(p) > 1}: raise ValueError(f"port(s) defined twice: {sorted(dup)}")
    vcco = {int(b): float(v) for b, v in (raw.get("vcco") or {}).items()}
    if bad := set(vcco) - set(package.io_banks): raise ValueError(f"vcco: no I/O bank {sorted(bad)} on {package.name}")
    return Design(package, blocks, vcco, set(raw.get("internal_vref") or []), set(raw.get("avoid") or []),
                  dict(raw.get("pins") or {}), bool(raw.get("use_config_pins")), raw.get("title", ""))
