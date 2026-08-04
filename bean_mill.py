import argparse
import json
import os
import time
from pathlib import Path

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")


def directory_bytes(root: Path) -> int:
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())


def grind(
    repo_path: Path,
    views: list[str],
    batch_size: int,
    threads: int,
    max_seq_length: int | None,
) -> dict:
    import torch

    torch.set_num_threads(threads)

    from codenib.cli import _selected_languages
    from codenib.compiler.index_builders import (
        IndexBuilderRegistry,
        register_default_builders,
    )
    from codenib.compiler.index_compiler import IndexCompiler, IndexCompilerConfig
    from codenib.compiler.manifest import MANIFEST_FILENAME
    from codenib.paths import repo_index_dir

    languages = _selected_languages(repo_path, [])
    registry = IndexBuilderRegistry()
    register_default_builders(
        registry,
        languages=languages,
        allow_partial_graph_languages=True,
        embedding_batch_size=batch_size,
        embedding_max_seq_length=max_seq_length,
    )
    compiler = IndexCompiler(
        registry,
        IndexCompilerConfig(index_types=views, languages=languages),
    )
    cache_dir = repo_index_dir(repo_path)

    started = time.time()
    manifest = compiler.compile_repo(
        str(repo_path), index_types=views, cache_dir=str(cache_dir)
    )
    elapsed = time.time() - started

    per_view = {}
    for view in views:
        entry = manifest.indexes.get(view)
        per_view[view] = {
            "status": getattr(entry, "status", "missing"),
            "build_seconds": (entry.metadata.get("build_duration_seconds") if entry else None),
            "current": manifest.index_is_current(view),
        }

    return {
        "repo": str(repo_path),
        "languages": languages,
        "views": per_view,
        "total_seconds": round(elapsed, 1),
        "index_bytes": directory_bytes(cache_dir),
        "index_dir": str(cache_dir),
        "manifest": str(cache_dir / MANIFEST_FILENAME),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo")
    parser.add_argument("--views", default="bm25,vector,symbol_graph")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--max-seq-length", type=int, default=0)
    parser.add_argument("--report", default="")
    arguments = parser.parse_args()

    os.environ["OMP_NUM_THREADS"] = str(arguments.threads)
    views = [v.strip() for v in arguments.views.split(",") if v.strip()]
    summary = grind(
        Path(arguments.repo).resolve(),
        views,
        arguments.batch_size,
        arguments.threads,
        arguments.max_seq_length or None,
    )
    summary["embedding_batch_size"] = arguments.batch_size
    summary["embedding_max_seq_length"] = arguments.max_seq_length or "model default"
    text = json.dumps(summary, indent=2)
    print(text)
    if arguments.report:
        Path(arguments.report).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
