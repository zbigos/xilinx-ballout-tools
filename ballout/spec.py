"""Load a design spec (YAML). docs/spec.md describes every key."""
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from .blocks import KINDS
from .blocks.base import Block
from .blocks.gt import Transceivers
from .model import Design
from .package import Package

DOWNLOADS = "https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files.html"
PARTS = Path(__file__).resolve().parent.parent / "parts"
KEYS = {"title", "part", "package_file", "vcco", "internal_vref", "avoid", "pins", "use_config_pins", "blocks"}


def find_package(part: str) -> Package:
    """`xc7a100tfgg484`, or a path to a package file."""
    path = Path(part)
    if path.is_file():
        return Package.load(path)
    path = PARTS / f"{part.lower()}pkg.txt"
    if not path.is_file():
        have = ", ".join(sorted(p.name[:-7] for p in PARTS.glob("*pkg.txt")))
        raise ValueError(f"no package file for {part!r} (have: {have}). Download the family's ZIP from {DOWNLOADS} "
                         f"and copy {path.name} into {PARTS}, or point package_file at it")
    return Package.load(path)


def load(path: str | Path) -> Design:
    path = Path(path)
    raw = _read(path)
    package = _package(path, raw)
    blocks = _blocks(raw, package)
    return Design(
        package,
        blocks,
        vcco=_vcco(raw, package),
        internal_vref=_internal_vref(raw, package),
        avoid={package.ball_name(ball, "avoid") for ball in _section(raw, "avoid", list)},
        locks=_locks(raw, package, blocks),
        use_config_pins=bool(raw.get("use_config_pins")),
        title=str(raw.get("title", "")),
    )


def _read(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ValueError(f"{path} is not valid YAML: {e}") from e
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    if unknown := set(raw) - KEYS:
        raise ValueError(f"{path}: unknown key(s) {sorted(unknown, key=str)}; allowed: {sorted(KEYS)}")
    return raw


def _section(raw: dict[str, Any], key: str, kind: type) -> Any:
    """An optional top-level list or mapping; empty if it is not there."""
    value = raw.get(key)
    if value is None:
        return kind()
    if not isinstance(value, kind):
        raise ValueError(f"{key}: expected a {'list' if kind is list else 'mapping'}, not {value!r}")
    return value


def _package(path: Path, raw: dict[str, Any]) -> Package:
    if "package_file" in raw:
        return Package.load(path.parent / raw["package_file"])
    if "part" in raw:
        return find_package(raw["part"])
    raise ValueError(f"{path}: set part or package_file")


def _blocks(raw: dict[str, Any], package: Package) -> list[Block]:
    blocks: list[Block] = []
    for options in _section(raw, "blocks", list):
        if not isinstance(options, dict):
            raise ValueError(f"blocks: expected a mapping with name and kind, not {options!r}")
        kind = options.get("kind")
        if kind not in KINDS:
            raise ValueError(f"block kind {kind!r}: use one of {sorted(KINDS)}")
        blocks.append(KINDS[kind](options, package))
    if twice := _repeated(b.name for b in blocks):
        raise ValueError(f"block name(s) used twice: {twice}")
    if twice := _repeated(s.port for b in blocks for s in b.signals()):
        raise ValueError(f"port(s) defined twice: {twice}")
    clock_owners = {b.name for b in blocks if isinstance(b, Transceivers) and b.has_refclk}
    for b in blocks:
        if (owner := b.opt.get("share_refclk")) and owner not in clock_owners:
            raise ValueError(f"{b.name}: share_refclk must name a gt block with its own reference clock, not {owner!r}")
    return blocks


def _repeated(names: Iterable[str]) -> list[str]:
    return sorted(name for name, n in Counter(names).items() if n > 1)


def _vcco(raw: dict[str, Any], package: Package) -> dict[int, float]:
    vcco = {int(bank): float(volts) for bank, volts in _section(raw, "vcco", dict).items()}
    if bad := set(vcco) - set(package.io_banks):
        raise ValueError(f"vcco: no I/O bank {sorted(bad)} on {package.name}")
    return vcco


def _internal_vref(raw: dict[str, Any], package: Package) -> set[int]:
    banks = set(_section(raw, "internal_vref", list))
    if bad := banks - set(package.io_banks):
        raise ValueError(f"internal_vref: no I/O bank {sorted(bad, key=str)} on {package.name}")
    return banks


def _locks(raw: dict[str, Any], package: Package, blocks: list[Block]) -> dict[str, str]:
    ports = {s.port for b in blocks for s in b.signals()}
    locks = {}
    for port, ball in _section(raw, "pins", dict).items():
        if port not in ports:
            raise ValueError(f"pins: {port} is not a port of any block")
        locks[port] = package.ball_name(ball, f"pins: {port}")
    return locks
