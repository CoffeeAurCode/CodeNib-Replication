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
   `PAPER_ARMS.md`.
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

Full step-by-step version, with checkpoints and troubleshooting, is in
[REPRODUCE.md](REPRODUCE.md). The short form:

```
# index — the right batch size depends on the repo's chunk-size distribution
python bean_mill.py <SalesRabbit> --batch-size 4 --threads 4
python bean_mill.py <Leadpipe>    --batch-size 8 --threads 4 --max-seq-length 512

# run part 1 (one results directory per repo)
python cafe.py --menus control,codenib --model gemma-4-31b --api-key-file <key> --out results_<repo>

# aggregate
python tasting_notes.py results_*/receipts.json --out RESULTS_ALL_ARMS.md
```

`tasting_notes.py` writes the generated summary table only. This file is written by
hand; do not point `--out` at it.

Indexing cost measured on CPU (no GPU): SalesRabbit 33 files → 212 s, 2.68 MB.
Leadpipe 249 files → 1,927 s, 20.3 MB. Both ≈ 85 KB of index per source file; the dense
view is >99.9% of build time and the lexical view is essentially free.

Note `bean_mill.py` exists because `codenib index` does not expose `--batch-size` or
`--max-seq-length`, though `register_default_builders()` accepts both. It drives the
identical compiler path the CLI uses. With CLI defaults, indexing SalesRabbit had not
finished after 45 minutes; at batch size 4 it took 212 seconds.

---

# Part 2 — the paper's own arms

Everything above swaps the **tool set**. The paper never does that: its arms share tools and
differ only in **prompt history**. This part implements the paper's actual Q5 experiment so
the 50–87% claim can be compared on equal terms.

**`eager` and `compact` use the control's tools** — `grep` and `read_file`, nothing else. No
MCP tools, so no tool-schema tax. CodeNib appears only *offline*, as the source of the
frozen candidates.

- `C₁₀` = top-10 embedding-ranked **L2** blocks, from
  `search_semantic(query=issue, top_k=10, level="l2")`, computed **once** per task into
  `candidates.json` and byte-identical across both arms. Nothing is retrieved during a run.
- **eager**: history starts `[S, Q‖C₁₀]`, never rewritten.
- **compact**: same start, then **one** deterministic rewrite to `[S, Q‖D]` after the first
  successful read, where `D` = deduped read paths + latest read in full + the first **600
  characters** of the latest assistant message. No summarizer.

`Receipt.compacted_at_turn` records when the rewrite fired, so the policy is auditable.

**A caveat that flatters *these* arms, stated in the same breath as the one that flatters the
tool-swap arm.** `candidate_tray.py` truncates each candidate block at **2,000 characters**
before it is rendered into `C₁₀`. That cap binds on 5 of 10 blocks for `sr-loop`, 3 for
`lp-decision`, 2 for `lp-city`, and 1 each for the remaining five tasks. It shrinks the
injected prefix, so it lowers eager and compact token counts — the two arms that produce the
headline below. The direction is safe for the conclusion (an uncapped `C₁₀` is re-charged
every turn by eager and discarded once by compact, so lifting the cap should widen the gap in
compact's favour, not close it), but it is measured under a cap the paper does not have.

## All four arms, 8 tasks, 32 runs

Per-task, as a percentage of the paired grep/read control:

| task | repo | codenib (tool swap) | eager | compact |
|------|------|--------------------:|------:|--------:|
| `lp-phone` | Leadpipe | 66.3% | 114.1% | **47.3%** |
| `lp-city` | Leadpipe | 85.2% | 114.7% | **78.7%** |
| `lp-dberror` | Leadpipe | 13.9% | 15.4% | **11.6%** |
| `lp-sms` | Leadpipe | 236.0% | 48.7% | **47.8%** |
| `lp-decision` | Leadpipe | 77.9% | 62.9% | 62.9% |
| `sr-hmac` | SalesRabbit | 410.1% | 157.0% | 139.1% |
| `sr-loop` | SalesRabbit | 411.9% | **559.7%** | 139.7% |
| `sr-slot` | SalesRabbit | 143.4% | 152.3% | 108.6% |

| arm | total tokens | aggregate | median | mean turns | found |
|-----|-------------:|----------:|-------:|-----------:|------:|
| control (`grep` + `read_file`) | 98,153 | 100% | 100% | 5.4 | 7/8 |
| codenib mcp (tool swap) | 97,659 | 99.5% | 114.3% | 2.6 | 8/8 |
| eager | 70,366 | 71.7% | 114.4% | 2.4 | 8/8 |
| **eager + compact** | **42,172** | **43.0%** | **70.8%** | 2.6 | **8/8** |

**Compact wins: 43.0% of control tokens — a 57% saving — with no correctness cost.**
Applying the paper's own selection rule (fewest tokens among arms meeting the quality
margin) selects **compact**, exactly as the paper selects Compact for Gemma.

**Compact buys those tokens with round trips.** The mean-turns column hides the mechanism:
compaction *increased* turn count on 4 of 8 tasks and reduced it on one.

| task | eager turns | compact turns |
|------|------------:|--------------:|
| `lp-dberror` | 2 | **3** |
| `lp-sms` | 3 | **4** |
| `sr-hmac` | 2 | **3** |
| `sr-slot` | 2 | **3** |
| `sr-loop` | 4 | **2** |
| `lp-phone`, `lp-city`, `lp-decision` | unchanged | unchanged |

The rewrite discards `C₁₀`, so when the first read was not the right file the agent has to go
looking again — `lp-dberror` and `sr-slot` each spend a fresh `grep` after the rewrite that
eager never needed. This cuts against the wall-clock argument made for the tool-swap arm
above: if fewer model invocations are a benefit there, more of them are a cost here. Compact
is still the arm the selection rule picks, on tokens. It is not free on latency.

## Split by repository — the finding that matters

| | control tokens | codenib | eager | **compact** |
|---|---:|---:|---:|---:|
| **Leadpipe (249 files), 5 tasks** | 87,325 | 71.8% | 44.1% | **32.3%** |
| **SalesRabbit (33 files), 3 tasks** | 10,828 | 323.0% | 294.4% | **129.3%** |

**On Leadpipe, compact uses 32.3% of grep/read — a 67.7% saving — inside the paper's 50–87%
band.** Eager (55.9% saving) is inside it too. Median compact on Leadpipe is 47.8%, a 52.2%
saving, also inside.

**On SalesRabbit every arm loses**, including the paper's schema-free ones (eager 294%).

This partly **exonerates Part 1's result**. The obvious explanation for the tool swap costing
4× on SalesRabbit was the ~875-token schema tax — but the paper's own arms carry no schema tax
and still lose there. **The dominant variable is neither the tool set nor the delivery policy;
it is whether the control agent's grep was going to succeed anyway.**

## Retention, isolated

Eager and compact receive identical candidates, so their direct contrast isolates the
one-time rewrite:

| scope | compact / eager |
|-------|----------------:|
| all 8 tasks | **59.9%** |
| Leadpipe | 73.2% |
| SalesRabbit | **43.9%** |

`sr-loop` is the extreme case: eager spent **20,912** tokens over 4 turns re-sending a
3,578-token `C₁₀` on every turn; compact spent **5,221** — **25% of eager**.

**The contrast is really over 7 tasks, not 8.** On `lp-decision` the agent answered directly
from `C₁₀` at turn 1 with **zero tool calls**, so no read ever succeeded and the rewrite never
fired (`compacted_at_turn = 0`). Compact degenerated to eager exactly as Eq. 4 specifies, and
the two arms produced byte-identical results — 4,986 tokens, 1 turn, the 62.9% appearing twice
in the per-task table above. It is correct behaviour, not a bug, but it contributes an
identical pair to the 59.9% ratio rather than an independent observation.

That run is also the one place the harness's own instruction was not honoured: the system
prompt says *"do not emit FILES until you have actually inspected the code"*, and both arms
cited `backend/app/ai/decision_engine.py` without inspecting anything. The candidates
contained the answer, so **`found` on `lp-decision` measures retrieval quality, not agent
behaviour.** Injected context makes that failure mode possible in a way the grep/read control
structurally cannot reproduce.

The paper reports Compact/Eager at **27.9% for Gemma 4-12B**; I measure **59.9%** on
`gemma-4-31b`. Same direction and same selection, roughly half the magnitude. With 8 tasks
against their 100 snapshots, agreement on sign and arm selection is all I would claim.

The paper's own caveat applies: **compaction is not universally good** — for Claude Haiku 4.5
it *raised* tokens to 123.3% of eager. This is a Gemma result, not a general one.

## Revised conclusion

1. **The paper's mechanism reproduces** where discovery is expensive: 32.3% of grep/read on
   Leadpipe, with 5/5 correctness against control's 4/5.
2. **Tool substitution is the weaker way to use CodeNib.** Tool swap 99.5% vs compact 43.0%
   — same retrieval engine, entirely different outcome. **How the evidence reaches the model
   matters more than which tools the model holds.**
3. **Repository scale gates everything.** Every arm loses on 33 files; every arm wins on 249.
4. **The schema tax is real but secondary** — it explains part of the tool-swap penalty, not
   the SalesRabbit penalty.

Part 1's headline ("the tool swap costs 4×, the paper does not reproduce") was accurate about
what it measured and **misleading as a summary of CodeNib**. The correct claim is narrower:
*the delivery policy matters more than the tools, and both matter far less than whether grep
was going to work anyway.*

## Reproducing part 2

```
python candidate_tray.py --codenib <exe> --codenib-home <dir> --out candidates.json
python cafe.py --menus eager,compact --candidates candidates.json --model gemma-4-31b \
    --api-key-file <key> --out results_paperarms
python tasting_notes.py results_*/receipts.json --out RESULTS_ALL_ARMS.md
```

Caveat carried from Part 1: `C₁₀` is 1.5k–4.2k tokens and eager re-charges it every turn.
And on `lp-sms` the target file was **absent** from `C₁₀` — the full behavioral question is a
worse embedding query than a distilled keyword one, though eager still halved the cost there.

