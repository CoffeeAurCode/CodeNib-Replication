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


def build_menu(menu_name: str, codenib_executable: str, home_directory: str):
    if menu_name == "filter":
        return FilterMenu()
    if menu_name == "espresso":
        return EspressoMenu(codenib_executable, home_directory)
    raise SystemExit(f"unknown menu: {menu_name}")


def render_table(receipts: list[dict]) -> str:
    by_order: dict[str, dict[str, dict]] = {}
    for row in receipts:
        by_order.setdefault(row["order_id"], {})[row["menu"]] = row

    lines = [
        "| task | control in-tok | control found | codenib in-tok | codenib found | tokens vs control |",
        "|------|---------------:|:-------------:|---------------:|:-------------:|------------------:|",
    ]
    ratios = []
    for order_id, arms in by_order.items():
        control = arms.get("filter")
        treatment = arms.get("espresso")
        control_tokens = control["input_tokens"] if control else 0
        treatment_tokens = treatment["input_tokens"] if treatment else 0
        ratio = ""
        if control_tokens and treatment_tokens:
            percentage = 100.0 * treatment_tokens / control_tokens
            ratios.append(percentage)
            ratio = f"{percentage:.1f}%"
        lines.append(
            "| {} | {} | {} | {} | {} | {} |".format(
                order_id,
                control_tokens or "-",
                ("yes" if control["found_expected_file"] else "no") if control else "-",
                treatment_tokens or "-",
                ("yes" if treatment["found_expected_file"] else "no") if treatment else "-",
                ratio,
            )
        )

    control_rows = [r for r in receipts if r["menu"] == "filter"]
    treatment_rows = [r for r in receipts if r["menu"] == "espresso"]
    lines.append("")
    lines.append(
        "control: {} runs, {} tokens total, {} found".format(
            len(control_rows),
            sum(r["input_tokens"] for r in control_rows),
            sum(1 for r in control_rows if r["found_expected_file"]),
        )
    )
    lines.append(
        "codenib: {} runs, {} tokens total, {} found".format(
            len(treatment_rows),
            sum(r["input_tokens"] for r in treatment_rows),
            sum(1 for r in treatment_rows if r["found_expected_file"]),
        )
    )
    if ratios:
        lines.append(f"median paired token ratio: {statistics.median(ratios):.1f}% of control")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gemma-4-31b")
    parser.add_argument("--api-key-file")
    parser.add_argument("--menus", default="filter,espresso")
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

    out_directory = Path(arguments.out)
    out_directory.mkdir(parents=True, exist_ok=True)
    receipts: list[dict] = []
    pour_rate = PourRate(
        requests_per_minute=arguments.requests_per_minute,
        tokens_per_minute=arguments.tokens_per_minute,
    )

    open_menus: dict[str, object] = {}
    for order in orders:
        for menu_name in menus:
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
            )
            print(f"[{order.order_id}] {menu_name} ...", flush=True)
            try:
                receipt = barista.serve(order)
            except Exception as error:
                import traceback

                print(
                    f"[{order.order_id}] {menu_name} FAILED: {type(error).__name__}: {error}",
                    flush=True,
                )
                traceback.print_exc()
                continue
            receipts.append(receipt.as_row())
            print(
                "[{}] {} -> in={} out={} turns={} found={}".format(
                    order.order_id,
                    menu_name,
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
