import argparse
import json
import statistics
from pathlib import Path

from order_book import ORDER_BOOK

REPO_LABEL = {order.order_id: Path(order.repo_path).name for order in ORDER_BOOK}

ARM_ORDER = ["control", "codenib", "eager", "compact", "filter", "espresso"]

ARM_LABEL = {
    "control": "control (grep + read_file)",
    "filter": "control (grep + read_file)",
    "codenib": "codenib mcp (tool swap)",
    "espresso": "codenib mcp (tool swap)",
    "eager": "eager (paper arm)",
    "compact": "eager + compact (paper arm)",
}

CANONICAL = {"filter": "control", "espresso": "codenib"}


def expand(patterns: list[str]) -> list[Path]:
    """Expand shell-style globs ourselves.

    PowerShell does not glob-expand arguments to native executables, so
    `results_*\\receipts.json` arrives here as a literal string. Without this the
    pattern silently matches nothing and we render an empty table.
    """
    found: list[Path] = []
    for pattern in patterns:
        normalized = pattern.replace("\\", "/")
        if any(character in normalized for character in "*?["):
            matches = sorted(Path().glob(normalized))
            if not matches:
                raise SystemExit(f"no receipts matched: {pattern}")
        else:
            matches = [Path(normalized)]
        found.extend(matches)
    return found


def collect(paths: list[Path]) -> list[dict]:
    rows = []
    seen = set()
    for path in paths:
        if not path.is_file():
            raise SystemExit(f"receipts file not found: {path}")
        for row in json.loads(path.read_text(encoding="utf-8")):
            row["menu"] = CANONICAL.get(row["menu"], row["menu"])
            key = (row["order_id"], row["menu"])
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
    return rows


def render(rows: list[dict]) -> str:
    if not rows:
        raise SystemExit("no receipts collected: refusing to write an empty table")
    present = [a for a in ARM_ORDER if any(r["menu"] == a for r in rows)]
    paired: dict[str, dict[str, dict]] = {}
    for row in rows:
        paired.setdefault(row["order_id"], {})[row["menu"]] = row

    sequence = [o.order_id for o in ORDER_BOOK if o.order_id in paired]

    lines = ["| task | repo | " + " | ".join(present) + " |"]
    lines.append("|---|---|" + "---|" * len(present))
    for order_id in sequence:
        arms = paired[order_id]
        cells = []
        for arm in present:
            row = arms.get(arm)
            if not row:
                cells.append("-")
                continue
            mark = "yes" if row["found_expected_file"] else "**NO**"
            cells.append(f"{row['input_tokens']:,} / {mark}")
        lines.append(f"| `{order_id}` | {REPO_LABEL.get(order_id,'?')} | " + " | ".join(cells) + " |")

    lines += ["", "### Totals", ""]
    lines.append("| arm | runs | total tokens | mean/task | mean turns | found | median vs control |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for arm in present:
        group = [r for r in rows if r["menu"] == arm]
        total = sum(r["input_tokens"] for r in group)
        ratios = [
            100.0 * a[arm]["input_tokens"] / a["control"]["input_tokens"]
            for a in paired.values()
            if arm in a and "control" in a and a["control"]["input_tokens"]
        ]
        ratio_text = "—" if arm == "control" or not ratios else f"{statistics.median(ratios):.0f}%"
        lines.append(
            "| {} | {} | {:,} | {:,} | {:.1f} | {}/{} | {} |".format(
                ARM_LABEL.get(arm, arm),
                len(group),
                total,
                round(total / len(group)),
                statistics.mean(r["turns"] for r in group),
                sum(1 for r in group if r["found_expected_file"]),
                len(group),
                ratio_text,
            )
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("receipts", nargs="+")
    parser.add_argument("--out", default="")
    arguments = parser.parse_args()
    rows = collect(expand(arguments.receipts))
    table = render(rows)
    print(table)
    if arguments.out:
        Path(arguments.out).write_text(table, encoding="utf-8")


if __name__ == "__main__":
    main()
