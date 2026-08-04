import argparse
import json
from pathlib import Path

from espresso_menu import EspressoMenu
from order_book import ORDER_BOOK

FROZEN_TOP_K = 10
FROZEN_LEVEL = "l2"
MAX_BLOCK_CHARACTERS = 2000


def parse_blocks(pieces: list[str]) -> list[dict]:
    blocks = []
    for piece in pieces:
        try:
            parsed = json.loads(piece)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            blocks.extend(item for item in parsed if isinstance(item, dict))
        elif isinstance(parsed, dict):
            blocks.append(parsed)
    return blocks


def fill_tray(codenib_executable: str, home_directory: str) -> dict:
    menu = EspressoMenu(codenib_executable, home_directory)
    tray: dict[str, list[dict]] = {}
    try:
        for order in ORDER_BOOK:
            menu.open_for(order)
            pieces = menu.serve_blocks(
                "search_semantic",
                {
                    "query": order.question,
                    "top_k": FROZEN_TOP_K,
                    "level": FROZEN_LEVEL,
                },
            )
            blocks = parse_blocks(pieces)[:FROZEN_TOP_K]
            if len(blocks) != FROZEN_TOP_K:
                print(
                    f"  warning: {order.order_id} returned {len(blocks)} blocks "
                    f"from {len(pieces)} content pieces",
                    flush=True,
                )
            tray[order.order_id] = [
                {
                    "name": block.get("node_name", ""),
                    "type": block.get("type", ""),
                    "file": repo_relative(block.get("file", ""), order.repo_path),
                    "start_line": block.get("start_line"),
                    "end_line": block.get("end_line"),
                    "content": (block.get("content") or "")[:MAX_BLOCK_CHARACTERS],
                }
                for block in blocks
            ]
            print(f"{order.order_id}: froze {len(tray[order.order_id])} L2 blocks", flush=True)
    finally:
        menu.close()
    return tray


def repo_relative(absolute: str, repo_path: str) -> str:
    normalized = absolute.replace("\\", "/")
    root = str(Path(repo_path).resolve()).replace("\\", "/")
    if normalized.lower().startswith(root.lower()):
        return normalized[len(root) :].lstrip("/")
    return normalized


def render_tray(blocks: list[dict]) -> str:
    lines = [
        "Ranked candidate code blocks retrieved for this issue "
        f"(top {FROZEN_TOP_K}, callable level):",
        "",
    ]
    for position, block in enumerate(blocks, 1):
        lines.append(
            f"[{position}] {block['file']}:{block['start_line']}-{block['end_line']} "
            f"{block['name']} ({block['type']})"
        )
        lines.append(block["content"])
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--codenib", required=True)
    parser.add_argument("--codenib-home", required=True)
    parser.add_argument("--out", default="candidates.json")
    arguments = parser.parse_args()
    tray = fill_tray(arguments.codenib, arguments.codenib_home)
    Path(arguments.out).write_text(json.dumps(tray, indent=2), encoding="utf-8")
    print(f"\nwrote {arguments.out}")


if __name__ == "__main__":
    main()
