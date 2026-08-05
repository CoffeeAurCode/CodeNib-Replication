# CodeNib-Replication

A partial, measured replication of *CodeNib: A Multi-View Data System for Serving Repository
Context to Coding Agents* (Yu et al., arXiv:2607.25431v1), run on a CPU-only Windows laptop
against two real private repositories.

**Headline:** the paper's `eager + compact` policy reproduces where discovery is expensive —
**32.3% of grep/read tokens** on a 249-file repository, inside the paper's claimed 50–87%
band, with 5/5 correctness against the control's 4/5. On a 33-file repository **every arm
loses**. The variable that decides the sign of the result is not the tool set and not the
delivery policy; it is whether the control agent's `grep` was going to succeed anyway.

Four arms, 8 behavioral tasks, 32 runs, `gemma-4-31b` at temperature 0:

| arm | what varies | total tokens | vs control | found |
|---|---|---:|---:|---:|
| control (`grep` + `read_file`) | — | 98,153 | 100% | 7/8 |
| codenib mcp (tool swap — *not* a paper arm) | tool set | 97,659 | 99.5% | 8/8 |
| eager (paper) | prompt history | 70,366 | 71.7% | 8/8 |
| **eager + compact (paper)** | prompt history | **42,172** | **43.0%** | **8/8** |

## Start here

| document | read it for |
|---|---|
| **[REPRODUCE.md](REPRODUCE.md)** | step-by-step reproduction, expected checkpoints, troubleshooting |
| **[RESULTS.md](RESULTS.md)** | the measured results and how to read them honestly |
| **[BUILD_LOG.md](BUILD_LOG.md)** | the running log — segfaults, wrong hypotheses, dead ends, in order |
| **[PAPER_ARMS.md](PAPER_ARMS.md)** | what the paper's arms actually are, and how the tool-swap arm differs |

## Not reproduced

Q3 (static vs live navigation) and Q4 (incremental maintenance) both need baselines that were
out of scope. The structural view (`symbol_graph`) **could not be built at all** — it requires
external SCIP binaries that `pip install codenib[graph]` does not provide — so the treatment
arm ran with two of the paper's three views.

The two target repositories are private and not included. `order_book.py` holds the eight
tasks; substitute your own repos and rewrite it.
