import os
from pathlib import Path

SKIPPED_DIRECTORIES = frozenset(
    {
        ".codenib_cache",
        ".env",
        ".git",
        ".hg",
        ".mypy_cache",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
        ".svn",
        ".tox",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "env",
        "htmlcov",
        "node_modules",
        "site",
        "target",
        "third_party",
        "vendor",
        "venv",
    }
)

SOURCE_SUFFIXES = frozenset(
    {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".c", ".h", ".cpp"}
)

SECRET_FILENAMES = frozenset({".env", ".env.local", ".env.production", ".npmrc", ".pypirc"})


def readable_source_files(root: Path):
    root = Path(root).resolve()
    for current, directories, filenames in os.walk(root):
        directories[:] = sorted(
            name
            for name in directories
            if name not in SKIPPED_DIRECTORIES and not name.startswith(".codenib")
        )
        for filename in sorted(filenames):
            if filename in SECRET_FILENAMES or filename.startswith(".env"):
                continue
            path = Path(current) / filename
            if path.suffix.lower() in SOURCE_SUFFIXES:
                yield path


def repo_relative(path: Path, root: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve())).replace("\\", "/")
    except ValueError:
        return str(path)
