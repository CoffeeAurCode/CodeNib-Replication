import re
from pathlib import Path

from brew_kit import Menu, Order
from repo_walk import readable_source_files, repo_relative

MAX_GREP_HITS = 40
MAX_LINE_CHARACTERS = 300
MAX_READ_LINES = 400


class FilterMenu(Menu):
    name = "filter"

    def __init__(self) -> None:
        self.grounds: Path | None = None

    def open_for(self, order: Order) -> None:
        self.grounds = Path(order.repo_path).resolve()

    def schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "grep",
                    "description": (
                        "Search the repository source files for a regular expression. "
                        "Returns matching lines as path:line: text."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pattern": {
                                "type": "string",
                                "description": "Python regular expression.",
                            },
                            "path_filter": {
                                "type": "string",
                                "description": "Optional substring the file path must contain.",
                            },
                        },
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": (
                        "Read a repository-relative source file. "
                        "Returns numbered lines."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {
                                "type": "string",
                                "description": "Repository-relative file path.",
                            },
                            "start_line": {"type": "integer"},
                            "end_line": {"type": "integer"},
                        },
                        "required": ["path"],
                    },
                },
            },
        ]

    def serve(self, tool_name: str, arguments: dict) -> str:
        if tool_name == "grep":
            return self._grep(
                arguments.get("pattern", ""),
                arguments.get("path_filter", ""),
            )
        if tool_name == "read_file":
            return self._read_file(
                arguments.get("path", ""),
                arguments.get("start_line"),
                arguments.get("end_line"),
            )
        return f"unknown tool: {tool_name}"

    def _grep(self, pattern: str, path_filter: str) -> str:
        if not pattern:
            return "grep needs a pattern"
        try:
            probe = re.compile(pattern, re.IGNORECASE)
        except re.error as error:
            return f"invalid regular expression: {error}"

        hits: list[str] = []
        for source in readable_source_files(self.grounds):
            relative = repo_relative(source, self.grounds)
            if path_filter and path_filter.lower() not in relative.lower():
                continue
            try:
                text = source.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if probe.search(line):
                    hits.append(f"{relative}:{number}: {line.strip()[:MAX_LINE_CHARACTERS]}")
                    if len(hits) >= MAX_GREP_HITS:
                        hits.append(f"... truncated at {MAX_GREP_HITS} matches")
                        return "\n".join(hits)
        return "\n".join(hits) if hits else "no matches"

    def _read_file(self, path: str, start_line, end_line) -> str:
        target = safe_join(self.grounds, path)
        if target is None:
            return f"path outside repository or missing: {path}"
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as error:
            return f"cannot read {path}: {error}"

        first = max(1, int(start_line)) if start_line else 1
        last = int(end_line) if end_line else first + MAX_READ_LINES - 1
        last = min(last, len(lines), first + MAX_READ_LINES - 1)
        if first > len(lines):
            return f"{path} has only {len(lines)} lines"

        body = [f"{number}: {lines[number - 1]}" for number in range(first, last + 1)]
        header = f"{repo_relative(target, self.grounds)} lines {first}-{last} of {len(lines)}"
        return header + "\n" + "\n".join(body)


def safe_join(root: Path, candidate: str) -> Path | None:
    if not candidate:
        return None
    cleaned = candidate.replace("\\", "/").lstrip("/")
    resolved = (root / cleaned).resolve()
    if root not in resolved.parents and resolved != root:
        return None
    if not resolved.is_file():
        return None
    return resolved
