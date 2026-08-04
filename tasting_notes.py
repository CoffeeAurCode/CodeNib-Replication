import argparse
import json
import statistics
from pathlib import Path

from order_book import ORDER_BOOK

REPO_LABEL = {}
for order in ORDER_BOOK:
    REPO_LABEL[order.order_id] = Path(order.repo_path).name


def collect(paths: list[Path]) -> list[dict]:
    rows = []
    seen = set()
    for path in paths:
        if not path.is_file():
            continue
        for row in json.loads(path.read_text(encoding="utf-8")):
            key = (row["order_id"], row["menu"])
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
    return rows


def render(rows: list[dict]) -> str:
    paired: dict[str, dict[str, dict]] = {}
    for row in rows:
        paired.setdefault(row["order_id"], {})[row["menu"]] = row

    order_sequence = [o.order_id for o in ORDER_BOOK if o.order_id in paired]

    lines = [
        "| task | repo | control tokens | control found | codenib tokens | codenib found | codenib / control |",
        "|------|------|---------------:|:-------------:|---------------:|:-------------:|------------------:|",
    ]
    citation_counts = {"filter": [], "espresso": []}
    for row in rows:
        citation_counts[row["menu"]].append(len(row["cited_paths"]))
    ratios = []
    for order_id in order_sequence:
        arms = paired[order_id]
        control = arms.get("filter")
        treatment = arms.get("espresso")
        control_tokens = control["input_tokens"] if control else None
        treatment_tokens = treatment["input_tokens"] if treatment else None
        ratio_text = "-"
        if control_tokens and treatment_tokens:
            ratio = 100.0 * treatment_tokens / control_tokens
            ratios.append(ratio)
            ratio_text = f"{ratio:.0f}%"
        lines.append(
            "| `{}` | {} | {} | {} | {} | {} | {} |".format(
                order_id,
                REPO_LABEL.get(order_id, "?"),
                f"{control_tokens:,}" if control_tokens else "-",
                mark(control),
                f"{treatment_tokens:,}" if treatment_tokens else "-",
                mark(treatment),
                ratio_text,
            )
        )

    control_rows = [r for r in rows if r["menu"] == "filter"]
    treatment_rows = [r for r in rows if r["menu"] == "espresso"]
    lines += ["", "### Totals", ""]
    lines.append(
        "| arm | runs | total input tokens | mean per task | mean turns | mean files cited | found the right file |"
    )
    lines.append(
        "|-----|-----:|-------------------:|--------------:|-----------:|-----------------:|---------------------:|"
    )
    for label, key, group in (
        ("control (grep + read_file)", "filter", control_rows),
        ("codenib mcp", "espresso", treatment_rows),
    ):
        if not group:
            continue
        total = sum(r["input_tokens"] for r in group)
        lines.append(
            "| {} | {} | {:,} | {:,} | {:.1f} | {:.1f} | {}/{} |".format(
                label,
                len(group),
                total,
                round(total / len(group)),
                statistics.mean(r["turns"] for r in group),
                statistics.mean(citation_counts[key]) if citation_counts[key] else 0.0,
                sum(1 for r in group if r["found_expected_file"]),
                len(group),
            )
        )
    if ratios:
        lines += [
            "",
            f"Median paired ratio: **{statistics.median(ratios):.0f}%** of control tokens "
            f"(paper's selected arms: 13-50% of grep/read).",
        ]
    return "\n".join(lines)


def mark(row) -> str:
    if row is None:
        return "-"
    return "yes" if row["found_expected_file"] else "**no**"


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
