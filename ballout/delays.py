"""Read package trace delays from Vivado's part export (tools/export_delays.tcl)."""
import csv
from pathlib import Path

Delay = tuple[float, float]          # (min ps, max ps)

BALL, LOW, HIGH = "Pin Number", "Min Trace Delay (ps)", "Max Trace Delay (ps)"


def read_delays(path: str | Path, package_name: str) -> dict[str, Delay]:
    """{ball: delay} from the CSV that Vivado's write_csv makes for a part."""
    lines = Path(path).read_text().splitlines()
    comments = [line for line in lines if line.startswith("#")]
    part = next((line.split("Part:")[1].split()[0] for line in comments if "Part:" in line), None)
    # Vivado writes xc7a100tfgg484-2 but xcku035-ffva1156-2-i
    if part and not part.lower().replace("-", "").startswith(package_name):
        raise ValueError(f"{path} holds delays for {part}, not {package_name}")
    rows = csv.DictReader(line for line in lines if line.strip() and not line.startswith("#"))
    if not {BALL, LOW, HIGH} <= set(rows.fieldnames or []):
        raise ValueError(f"{path}: expected Vivado's write_csv output with {BALL}, {LOW} and {HIGH}")
    return {r[BALL]: (float(r[LOW]), float(r[HIGH])) for r in rows if r[LOW] and r[HIGH]}
