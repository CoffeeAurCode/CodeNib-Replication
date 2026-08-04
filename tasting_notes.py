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


def collect(paths: list[Path]) -> list[dict]:
    rows = []
    seen = set()
    for path in paths:
        if not path.is_file():
            continue
        for row in json.loads(path.read_text(encoding="utf-8")):
            row["menu"] = CANONICAL.get(row["menu"], row["menu"])
            key = (row["order_id"], row["menu"])
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
    return rows


def render(rows: list[dict]) -> str:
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
    rows = collect([Path(p) for p in arguments.receipts])
    table = render(rows)
    print(table)
    if arguments.out:
        Path(arguments.out).write_text(table, encoding="utf-8")


if __name__ == "__main__":
    main()
