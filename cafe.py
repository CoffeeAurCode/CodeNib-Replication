import argparse
import json
import os
import statistics
import sys
from pathlib import Path

from brew_kit import Barista, PourRate, Roast
from espresso_menu import EspressoMenu
from filter_menu import FilterMenu
from order_book import ORDER_BOOK

HERE = Path(__file__).resolve().parent


def load_api_key(explicit: str | None) -> str:
    if explicit and Path(explicit).is_file():
        return Path(explicit).read_text(encoding="utf-8-sig").strip()
    if explicit:
        return explicit.strip()
    from_environment = os.environ.get("CEREBRAS_API_KEY", "")
    if from_environment:
        return from_environment.strip()
    raise SystemExit("no API key: pass --api-key-file or set CEREBRAS_API_KEY")


ARMS = {
    "control": ("filter", "plain"),
    "codenib": ("espresso", "plain"),
    "eager": ("filter", "eager"),
    "compact": ("filter", "compact"),
}


def build_menu(menu_name: str, codenib_executable: str, home_directory: str):
    if menu_name == "filter":
        return FilterMenu()
    if menu_name == "espresso":
        return EspressoMenu(codenib_executable, home_directory)
    raise SystemExit(f"unknown menu: {menu_name}")


def load_candidates(path: str) -> dict:
    if not path:
        return {}
    target = Path(path)
    if not target.is_file():
        raise SystemExit(f"candidates file not found: {target}")
    from candidate_tray import render_tray

    raw = json.loads(target.read_text(encoding="utf-8"))
    return {order_id: render_tray(blocks) for order_id, blocks in raw.items()}


def render_table(receipts: list[dict]) -> str:
    arm_names = list(dict.fromkeys(row["menu"] for row in receipts))
    by_order: dict[str, dict[str, dict]] = {}
    for row in receipts:
        by_order.setdefault(row["order_id"], {})[row["menu"]] = row

    header = "| task | " + " | ".join(f"{a} tok / found" for a in arm_names) + " |"
    lines = [header, "|---" * (len(arm_names) + 1) + "|"]
    for order_id, arms in by_order.items():
        cells = []
        for arm in arm_names:
            row = arms.get(arm)
            cells.append(
                f"{row['input_tokens']} / {'yes' if row['found_expected_file'] else 'NO'}"
                if row
                else "-"
            )
        lines.append(f"| {order_id} | " + " | ".join(cells) + " |")

    lines.append("")
    for arm in arm_names:
        rows = [r for r in receipts if r["menu"] == arm]
        total = sum(r["input_tokens"] for r in rows)
        lines.append(
            "{}: {} runs, {} tokens total, {} found, {:.1f} mean turns".format(
                arm,
                len(rows),
                total,
                sum(1 for r in rows if r["found_expected_file"]),
                statistics.mean(r["turns"] for r in rows) if rows else 0.0,
            )
        )

    if "control" in arm_names:
        for arm in arm_names:
            if arm == "control":
                continue
            ratios = [
                100.0 * arms[arm]["input_tokens"] / arms["control"]["input_tokens"]
                for arms in by_order.values()
                if arm in arms and "control" in arms and arms["control"]["input_tokens"]
            ]
            if ratios:
                lines.append(
                    f"median {arm}/control token ratio: {statistics.median(ratios):.1f}%"
                )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemma-4-31b")
    parser.add_argument("--api-key-file")
    parser.add_argument("--menus", default="control,codenib")
    parser.add_argument("--candidates", default="")
    parser.add_argument("--orders", default="")
    parser.add_argument("--max-turns", type=int, default=16)
    parser.add_argument("--codenib", default=str(HERE / ".." / "nibenv" / "Scripts" / "codenib.exe"))
    parser.add_argument("--codenib-home", default="")
    parser.add_argument("--out", default=str(HERE / "results"))
    parser.add_argument("--requests-per-minute", type=int, default=5)
    parser.add_argument("--tokens-per-minute", type=int, default=30000)
    arguments = parser.parse_args()

    roast = Roast(
        model=arguments.model,
        api_key=load_api_key(arguments.api_key_file),
        max_turns=arguments.max_turns,
    )
    selected = [o.strip() for o in arguments.orders.split(",") if o.strip()]
    orders = [o for o in ORDER_BOOK if not selected or o.order_id in selected]
    menus = [m.strip() for m in arguments.menus.split(",") if m.strip()]
    candidates = load_candidates(arguments.candidates)
    if any(ARMS.get(m, ("", ""))[1] in ("eager", "compact") for m in menus) and not candidates:
        raise SystemExit("eager/compact arms need --candidates candidates.json")

    out_directory = Path(arguments.out)
    out_directory.mkdir(parents=True, exist_ok=True)
    receipts: list[dict] = []
    pour_rate = PourRate(
        requests_per_minute=arguments.requests_per_minute,
        tokens_per_minute=arguments.tokens_per_minute,
    )

    open_menus: dict[str, object] = {}
    for order in orders:
        for arm_name in menus:
            if arm_name not in ARMS:
                raise SystemExit(f"unknown arm: {arm_name}; choose from {sorted(ARMS)}")
            menu_name, style = ARMS[arm_name]
            if menu_name not in open_menus:
                open_menus[menu_name] = build_menu(
                    menu_name, arguments.codenib, arguments.codenib_home
                )
            menu = open_menus[menu_name]
            barista = Barista(
                roast,
                menu,
                transcript_dir=out_directory / "transcripts",
                pour_rate=pour_rate,
                style=style,
                candidates=candidates.get(order.order_id, ""),
                arm_name=arm_name,
            )
            print(f"[{order.order_id}] {arm_name} ...", flush=True)
            try:
                receipt = barista.serve(order)
            except Exception as error:
                import traceback

                print(
                    f"[{order.order_id}] {arm_name} FAILED: {type(error).__name__}: {error}",
                    flush=True,
                )
                traceback.print_exc()
                continue
            receipts.append(receipt.as_row())
            print(
                "[{}] {} -> in={} out={} turns={} found={}".format(
                    order.order_id,
                    arm_name,
                    receipt.input_tokens,
                    receipt.output_tokens,
                    receipt.turns,
                    receipt.found_expected_file,
                ),
                flush=True,
            )
            (out_directory / "receipts.json").write_text(
                json.dumps(receipts, indent=2), encoding="utf-8"
            )

    for menu in open_menus.values():
        menu.close()

    table = render_table(receipts)
    (out_directory / "table.md").write_text(table, encoding="utf-8")
    print()
    print(table)


if __name__ == "__main__":
    sys.exit(main())
