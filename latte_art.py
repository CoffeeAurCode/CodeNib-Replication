"""Draw the per-task arm comparison straight from the receipts.

Writes two SVGs — one stepped for a light page, one for a dark one — because
GitHub serves both and a chart with a baked white background glows in a box on
half of them. No plotting library: the whole thing is a few hundred lines of
path arithmetic, which keeps the repo's install to `codenib` and nothing else.

    python latte_art.py results_*/receipts.json --out assets
"""

import argparse
import math
import statistics
import sys
from pathlib import Path

from order_book import ORDER_BOOK
from tasting_notes import collect, expand

REPO_LABEL = {order.order_id: Path(order.repo_path).name for order in ORDER_BOOK}

# Source-file counts are the chunker's, not the disk's. Raw file counts are
# meaningless here: 6,032 of SalesRabbit's TS/JS files are node_modules and
# 8,558 of Leadpipe's Python files are backend/.venv. See REPRODUCE.md §2.
REPO_FILES = {"Leadpipe_CRM": 249, "SalesRabbit_automation": 33}
REPO_ORDER = ["Leadpipe_CRM", "SalesRabbit_automation"]

SERIES = [
    ("codenib", "codenib mcp (tool swap)"),
    ("eager", "eager"),
    ("compact", "eager + compact"),
]

# Categorical slots 1-3, stepped per surface. Validated all-pairs against the
# two surfaces GitHub actually renders on (#ffffff / #0d1117): CVD deltaE 9.2
# light and 9.4 dark, normal-vision 24.0 and 20.9. The light aqua sits at
# 2.82:1, under 3:1 -- every bar carries a printed value and the README repeats
# the whole table underneath, so the colour is never load-bearing alone.
THEMES = {
    "light": {
        "series": {"codenib": "#2a78d6", "eager": "#eb6834", "compact": "#1baf7a"},
        "primary": "#0b0b0b",
        "secondary": "#52514e",
        "muted": "#898781",
        "grid": "#e1e0d9",
        "baseline": "#8b8a84",
    },
    "dark": {
        "series": {"codenib": "#3987e5", "eager": "#d95926", "compact": "#199e70"},
        "primary": "#ffffff",
        "secondary": "#c3c2b7",
        "muted": "#898781",
        "grid": "#2c2c2a",
        "baseline": "#6f6e69",
    },
}

# Single quotes inside the value on purpose: this goes into a double-quoted XML
# attribute, and "Segoe UI" would close it early. Browsers paper over that by
# falling back to a serif; GitHub's SVG sanitizer is less forgiving.
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Consolas, monospace"

WIDTH = 1200
PLOT_LEFT = 200
PLOT_RIGHT = 1120
DOMAIN_LOW = 8.0
DOMAIN_HIGH = 600.0
TICKS = [10, 25, 50, 200, 400]

TITLE_Y = 36
SUBTITLE_Y = 62
LEGEND_Y = 96
AXIS_TOP_Y = 128
PLOT_TOP = 142
BAR_HEIGHT = 15
BAR_GAP = 3
ROW_PITCH = 66
BLOCK_HEADER = 34
BLOCK_GAP = 24
CORNER = 4


def scale(value: float) -> float:
    """Log position. Ratios are multiplicative, so 200% and 50% should sit the
    same distance either side of the control line -- on a linear axis they do
    not, and sr-loop's 560% would flatten everything else into the gutter."""
    clamped = min(max(value, DOMAIN_LOW), DOMAIN_HIGH)
    span = math.log10(DOMAIN_HIGH) - math.log10(DOMAIN_LOW)
    fraction = (math.log10(clamped) - math.log10(DOMAIN_LOW)) / span
    return PLOT_LEFT + fraction * (PLOT_RIGHT - PLOT_LEFT)


def bar_path(baseline_x: float, value_x: float, top: float, height: float) -> str:
    """Bar with rounded corners on the data end only, square where it meets the
    control line -- the anchored end reads as attached rather than floating."""
    radius = min(CORNER, height / 2, abs(value_x - baseline_x))
    if radius <= 0.5:
        left, right = sorted((baseline_x, value_x))
        return f'M{left:.1f},{top:.1f} H{right:.1f} V{top + height:.1f} H{left:.1f} Z'
    bottom = top + height
    if value_x >= baseline_x:
        return (
            f'M{baseline_x:.1f},{top:.1f} H{value_x - radius:.1f} '
            f'Q{value_x:.1f},{top:.1f} {value_x:.1f},{top + radius:.1f} '
            f'V{bottom - radius:.1f} '
            f'Q{value_x:.1f},{bottom:.1f} {value_x - radius:.1f},{bottom:.1f} '
            f'H{baseline_x:.1f} Z'
        )
    return (
        f'M{baseline_x:.1f},{top:.1f} H{value_x + radius:.1f} '
        f'Q{value_x:.1f},{top:.1f} {value_x:.1f},{top + radius:.1f} '
        f'V{bottom - radius:.1f} '
        f'Q{value_x:.1f},{bottom:.1f} {value_x + radius:.1f},{bottom:.1f} '
        f'H{baseline_x:.1f} Z'
    )


def text(x, y, content, fill, size=19, anchor="start", weight=400, font=FONT):
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{font}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">'
        f'{content}</text>'
    )


def build_ratios(rows: list[dict]) -> dict[str, dict[str, float]]:
    by_task: dict[str, dict[str, dict]] = {}
    for row in rows:
        by_task.setdefault(row["order_id"], {})[row["menu"]] = row

    ratios: dict[str, dict[str, float]] = {}
    for order_id, arms in by_task.items():
        control = arms.get("control")
        if not control or not control["input_tokens"]:
            continue
        entry = {
            key: 100.0 * arms[key]["input_tokens"] / control["input_tokens"]
            for key, _ in SERIES
            if key in arms
        }
        if entry:
            entry["_control"] = control["input_tokens"]
            ratios[order_id] = entry
    return ratios


def render(ratios: dict[str, dict[str, float]], theme_name: str) -> str:
    theme = THEMES[theme_name]
    colors = theme["series"]
    baseline_x = scale(100.0)

    blocks = []
    for repo in REPO_ORDER:
        tasks = [t for t in ratios if REPO_LABEL.get(t) == repo]
        if tasks:
            blocks.append((repo, sorted(tasks, key=lambda t: ratios[t].get("compact", 0))))

    group_height = len(SERIES) * BAR_HEIGHT + (len(SERIES) - 1) * BAR_GAP
    height = PLOT_TOP
    for index, (_, tasks) in enumerate(blocks):
        height += BLOCK_HEADER + len(tasks) * ROW_PITCH
        if index < len(blocks) - 1:
            height += BLOCK_GAP
    plot_bottom = height - (ROW_PITCH - group_height) + 6
    height = plot_bottom + 58

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height:.0f}" '
        f'width="100%" role="img" aria-label="Input tokens per task as a percentage '
        f'of the paired grep/read control, for three arms across eight tasks.">'
    ]

    out.append(text(0, TITLE_Y, "Input tokens as a share of the grep/read control",
                    theme["primary"], size=26, weight=600))
    out.append(text(0, SUBTITLE_Y,
                    "8 tasks, gemma-4-31b at temperature 0. Left of the line is cheaper "
                    "than plain grep + read_file.",
                    theme["secondary"], size=18))

    legend_x = 0.0
    for key, label in SERIES:
        out.append(
            f'<rect x="{legend_x:.1f}" y="{LEGEND_Y - 11:.1f}" width="14" height="14" '
            f'rx="3" fill="{colors[key]}"/>'
        )
        out.append(text(legend_x + 22, LEGEND_Y, label, theme["secondary"], size=18))
        legend_x += 22 + len(label) * 10.1 + 30

    for tick in TICKS:
        tick_x = scale(tick)
        out.append(
            f'<line x1="{tick_x:.1f}" y1="{PLOT_TOP - 4:.1f}" x2="{tick_x:.1f}" '
            f'y2="{plot_bottom:.1f}" stroke="{theme["grid"]}" stroke-width="1"/>'
        )
        out.append(text(tick_x, AXIS_TOP_Y, f"{tick}%", theme["muted"], size=17,
                        anchor="middle"))

    out.append(
        f'<line x1="{baseline_x:.1f}" y1="{PLOT_TOP - 14:.1f}" x2="{baseline_x:.1f}" '
        f'y2="{plot_bottom:.1f}" stroke="{theme["baseline"]}" stroke-width="2"/>'
    )
    out.append(text(baseline_x, AXIS_TOP_Y, "control = 100%", theme["secondary"],
                    size=17, anchor="middle", weight=600))

    cursor = PLOT_TOP
    for index, (repo, tasks) in enumerate(blocks):
        files = REPO_FILES.get(repo)
        heading = f"{repo}  ·  {files} source files" if files else repo
        out.append(text(0, cursor + 20, heading, theme["primary"], size=20, weight=600))
        cursor += BLOCK_HEADER

        for task in tasks:
            entry = ratios[task]
            out.append(text(170, cursor + 20, task, theme["primary"], size=19,
                            anchor="end", font=MONO))
            out.append(text(170, cursor + 42, f'{entry["_control"]:,} tok', theme["muted"],
                            size=15, anchor="end"))
            for slot, (key, _) in enumerate(SERIES):
                if key not in entry:
                    continue
                value = entry[key]
                top = cursor + slot * (BAR_HEIGHT + BAR_GAP)
                value_x = scale(value)
                out.append(
                    f'<path d="{bar_path(baseline_x, value_x, top, BAR_HEIGHT)}" '
                    f'fill="{colors[key]}"/>'
                )
                goes_right = value_x >= baseline_x
                out.append(text(
                    value_x + (9 if goes_right else -9),
                    top + BAR_HEIGHT - 2.5,
                    f"{value:.1f}%",
                    theme["secondary"],
                    size=16,
                    anchor="start" if goes_right else "end",
                ))
            cursor += ROW_PITCH

        if index < len(blocks) - 1:
            cursor += BLOCK_GAP

    out.append(text(baseline_x - 14, plot_bottom + 30, "cheaper", theme["muted"],
                    size=17, anchor="end"))
    out.append(text(baseline_x + 14, plot_bottom + 30, "costlier", theme["muted"], size=17))
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("receipts", nargs="+")
    parser.add_argument("--out", default="assets")
    arguments = parser.parse_args()

    rows = collect(expand(arguments.receipts))
    ratios = build_ratios(rows)
    if not ratios:
        raise SystemExit("no task had both a control and a treatment receipt")

    out_directory = Path(arguments.out)
    out_directory.mkdir(parents=True, exist_ok=True)
    for theme_name in THEMES:
        target = out_directory / f"arms-{theme_name}.svg"
        target.write_text(render(ratios, theme_name), encoding="utf-8")
        print(f"wrote {target}")

    for key, label in SERIES:
        values = [entry[key] for entry in ratios.values() if key in entry]
        if values:
            print(f"  {label}: median {statistics.median(values):.1f}% of control "
                  f"over {len(values)} tasks")


if __name__ == "__main__":
    sys.exit(main())
