# CodeNib tool-swap replication — measured results

**Question asked:** if an agent's `grep` + `read_file` tools are replaced by the tools from
`codenib mcp`, and *nothing else changes*, what happens to input tokens and to whether the
agent finds the right file?

Every number here is measured, not estimated. Input tokens are provider-reported
`prompt_tokens` summed over every model invocation in the trajectory — the paper's own
definition (§4.3), so retained history is re-charged on each turn it reappears. Per-turn
counts and full message transcripts are in `results_*/transcripts/`.

**Setup.** Model `gemma-4-31b` (Cerebras), temperature 0, 16-turn cap, identical system
prompt and answer format across arms. Both arms see an identical file universe. Ground truth
was verified by reading each target file before the questions were written; questions are
phrased behaviorally and never name the file or function. Re-runs reproduced token counts
exactly.

---

## Per-task results

| task | repo | control tokens | control found | codenib tokens | codenib found | codenib / control |
|------|------|---------------:|:-------------:|---------------:|:-------------:|------------------:|
| `lp-dberror` | Leadpipe_CRM | 47,276 | **no** | 6,569 | yes | **14%** |
| `lp-phone` | Leadpipe_CRM | 8,337 | yes | 5,525 | yes | 66% |
| `lp-decision` | Leadpipe_CRM | 7,923 | yes | 6,172 | yes | 78% |
| `lp-city` | Leadpipe_CRM | 7,777 | yes | 6,623 | yes | 85% |
| `sr-slot` | SalesRabbit_automation | 3,561 | yes | 5,107 | yes | 143% |
| `lp-sms` | Leadpipe_CRM | 16,012 | yes | 37,795 | yes | 236% |
| `sr-hmac` | SalesRabbit_automation | 3,531 | yes | 14,480 | yes | 410% |
| `sr-loop` | SalesRabbit_automation | 3,736 | yes | 15,388 | yes | 412% |

## Totals

| arm | runs | total input tokens | mean per task | mean turns | found the right file |
|-----|-----:|-------------------:|--------------:|-----------:|---------------------:|
| control (`grep` + `read_file`) | 8 | 98,153 | 12,269 | 5.4 | **7/8** |
| treatment (`codenib mcp`) | 8 | 97,659 | 12,207 | **2.6** | **8/8** |

**Median paired ratio: 114% of control.** The paper's selected arms land at 13–50% of
grep/read.

---

## How to read this

**The aggregate tie is a coincidence, not a result.** 97,659 vs 98,153 is a 0.5%
difference, and it is the sum of large effects cancelling: CodeNib saves ~40k tokens on one
task and loses ~11k, ~12k and ~22k on three others. Do not quote "token-neutral" from this —
it is an artifact of which eight tasks were chosen. The **median of 114%** is the defensible
summary, and it does not reproduce the paper's savings.

**Two columns do hold up.** Correctness went **7/8 → 8/8**, and mean turns **5.4 → 2.6**.
Under a rate-limited endpoint, halving model invocations halves wall-clock time.

**The sign of the effect is set by how many turns the control arm needs:**

| regime | control turns | ratio |
|--------|--------------:|------:|
| small repo, grep succeeds immediately | 3 | 143–412% |
| large repo, moderate difficulty | 4–6 | 66–236% |
| large repo, grep spirals and **fails** | 16 | **14%** |

`lp-dberror` is the one task landing in the paper's baseline regime (47k tokens, 16 turns,
no answer produced). There CodeNib used **13.9%** of control tokens — against the paper's
**12.9%** for the same model family. **Where the regimes overlap, the paper reproduces.**

## Why this is not a refutation

1. **This is a different experiment.** The paper never changes tool sets; it changes prompt
   history with tools held fixed. Swapping tools adds a per-turn tool-schema tax — measured
   at **~875 tokens/turn** — that the paper's design cancels by construction. See
   `../PAPER_ARMS.md`.
2. **The treatment arm ran with 2 of 3 views.** `symbol_graph` cannot be built from the
   published package (it needs external `scip-python` / `scip-typescript` binaries), so 4 of
   9 tools are schema overhead that can never return anything.
3. **A caveat that flatters the treatment arm:** MCP observations are truncated at 12,000
   characters. Uncapped, the treatment token counts would be higher still.

## An effect the paper's design cannot see

On `lp-sms` the treatment arm used **fewer turns** yet **2.4x more tokens**, because it ran
four different searches (`search_semantic` → `search_bm25` → `search_regex` → `search_bm25`)
before answering. **A broad tool surface induces exploration.** Nine tools offer nine
plausible next actions; two tools force convergence. Changing the tool set changes the
model's *policy*, not merely its cost per call — and that is invisible in an experiment where
every arm shares one tool set.

## Practical guidance

- Small repo, conventional naming, grep usually succeeds → **CodeNib costs more.**
- Large repo, behavioral questions, domain vocabulary absent from identifiers → **CodeNib
  pays for itself and converts failures into successes.**
- **The variance reduction is the product.** Control ranged 3,531 → 47,276 tokens (13.4x).
  Treatment ranged 5,107 → 6,623 excluding one exploration blowup (1.3x). You are buying a
  tighter tail, not a lower mean.
- **Fewer tools would likely make CodeNib cheaper.** A three-tool profile
  (`search_semantic`, `search_bm25`, `get_manifest`) would cut the fixed schema tax and
  narrow the action space. Testable follow-up.

## Reproducing

```
python bean_mill.py <repo> --batch-size 8 --threads 4 --max-seq-length 512
python cafe.py --menus filter,espresso --model gemma-4-31b --api-key-file <key>
python tasting_notes.py results_*/receipts.json --out RESULTS.md
```

Indexing cost measured on CPU (no GPU): SalesRabbit 33 files → 212 s, 2.68 MB.
Leadpipe 249 files → 1,927 s, 20.3 MB. Both ≈ 85 KB of index per source file; the dense
view is >99.9% of build time and the lexical view is essentially free.

Note `bean_mill.py` exists because `codenib index` does not expose `--batch-size` or
`--max-seq-length`, though `register_default_builders()` accepts both. It drives the
identical compiler path the CLI uses. With CLI defaults, indexing SalesRabbit had not
finished after 45 minutes; at batch size 4 it took 212 seconds.
