"""Package trace delays: read Vivado's export, write one line per placed port."""
import csv
from pathlib import Path


def read(path, package_name):
    """{ball: (min ps, max ps)} from the CSV that Vivado's write_csv makes for a part."""
    lines = Path(path).read_text().splitlines()
    part = next((line.split("Part:")[1].split()[0] for line in lines if line.startswith("#") and "Part:" in line), None)
    # Vivado writes xc7a100tfgg484-2 but xcku035-ffva1156-2-i
    if part and not part.lower().replace("-", "").startswith(package_name):
        raise ValueError(f"{path} holds delays for {part}, not {package_name}")
    rows = csv.DictReader(line for line in lines if line.strip() and not line.startswith("#"))
    low, high = "Min Trace Delay (ps)", "Max Trace Delay (ps)"
    if not {"Pin Number", low, high} <= set(rows.fieldnames or []):
        raise ValueError(f"{path}: expected Vivado's write_csv output with Pin Number, {low} and {high}")
    return {r["Pin Number"]: (float(r[low]), float(r[high])) for r in rows if r[low] and r[high]}


def write(board, path):
    """delays.csv: the package delay of every placed port. Blank where Vivado gives none."""
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["port", "ball", "block", "group", "min_ps", "max_ps", "mean_ps"])
        for port, ball in board.ball_of.items():
            signal = board.signal_at[ball]
            low, high = board.package.delays.get(ball, ("", ""))
            mean = round((low + high) / 2, 3) if low != "" else ""
            w.writerow([port, ball, signal.block, signal.group or "", low, high, mean])
