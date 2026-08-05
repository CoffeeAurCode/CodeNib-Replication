# REPRODUCE — running this CodeNib replication from a clean machine

Everything needed to re-run the experiment lives in this folder. This file is the
operational companion to `BUILD_LOG.md`: the log says *what happened and why*, this says
*what to type and what you should see*.

Paper: *CodeNib: A Multi-View Data System for Serving Repository Context to Coding Agents*,
Yu et al., arXiv:2607.25431v1 (`CodeNib.pdf`, gitignored — fetch it yourself).

House rules carried over from the log, because they change how you should read every number
below:

- **Measured numbers are unlabelled. Anything computed or estimated is labelled as such.**
- A checkpoint that disagrees with the table is a finding, not a failure. Record it.
- Nothing writes into the target repositories; all index artifacts live under `CODENIB_HOME`.

---

## What this reproduces, and what it does not

| Paper question | Status here |
|---|---|
| **Q5 — context policies** (`grep/read` vs `eager` vs `eager+compact`) | **reproduced** on 8 tasks × 2 repos |
| **Tool substitution** (`grep`/`read_file` → `codenib mcp`) — *not a paper arm* | reproduced; this is the extra arm, see `PAPER_ARMS.md` |
| Indexing cost + index size on CPU | measured |
| Retrieval quality (rank-1 recall on behavioral queries) | measured |
| **Q3** static vs live navigation (4.7× latency) | **not attempted** — needs a live LSP baseline |
| **Q4** incremental maintenance (8.7× / 25.4×) | **not attempted** — needs the offline rebuild baseline |
| Structural view (`symbol_graph`) | **could not be built** — see step 3.4 |

Read `PAPER_ARMS.md` before interpreting anything. The paper's arms hold the tool set fixed
and vary prompt history; the tool-swap arm does the opposite. Comparing the wrong pair
produces a confident wrong conclusion — mine, for most of session 1.

---

## 0. Baseline machine

The reference numbers in this file came off this box. Yours will differ; the *ratios* are
the part that should survive.

| | this replication | the paper |
|---|---|---|
| OS | Windows 11, PowerShell 5.1 | Linux |
| CPU | AMD Ryzen 5 7530U (6c/12t) | 2× Xeon Gold 5416S |
| GPU | **none** | H100 80 GB |
| RAM | 15.3 GB | — |
| Free disk | 43.3 GB | — |
| Embedding model | `nomic-ai/CodeRankEmbed` (what `codenib` ships) | `Qwen3-Embedding-0.6B` (what the paper evaluates) |
| Agent model | `gemma-4-31b` (Cerebras free tier) | 5 models incl. Gemma 4-12B |

Wall-clock timings below are absolute costs on CPU-only hardware. They are **not**
comparable to the paper's and should not be quoted as such. Token counts *are* comparable —
they do not depend on hardware.

**Budget (estimated):** ~45 min indexing both repos, ~15 min setup, and roughly 1.5–2 h for
all 32 agent runs if your endpoint caps you at 5 requests/minute. The rate limit, not the
compute, is the wall.

---

## 1. Environment

Do **not** install into system Python. On this box that was 3.14, where `faiss-cpu` and
`tree-sitter` wheels lag. Pin 3.12 in a throwaway venv — the whole thing is deletable as one
directory.

```powershell
cd C:\Users\BIT\Coding\CodeNib-Learning\CodeNib-Replication
uv venv nibenv --python 3.12
uv pip install --python nibenv\Scripts\python.exe "codenib[semantic,graph,mcp]" mcp
```

**Install `codenib` with the extras, not bare.** A default `pip install codenib` gives you
**one of the paper's three views** — lexical only. Verify before you index anything:

```powershell
nibenv\Scripts\codenib.exe doctor
```

Expected: `core`, `semantic`, `graph`, `mcp` all OK. `LiteLLM` missing is fine — the harness
here talks to the model over plain `urllib`, no LiteLLM.

| install | time | packages | venv size |
|---|---:|---:|---:|
| `codenib` bare | 8.3 s | 24 | small |
| `+ [semantic,graph,mcp]` | 102.7 s | +55 (torch 116 MiB, faiss, transformers) | **863.2 MB** |

The `zoekt` extra is deliberately skipped — it shells out to a Go binary. Lexical view is
BM25 only, which is a supported configuration in the paper's own presets.

### 1.1 Two environment variables you cannot skip on Windows

```powershell
$env:KMP_DUPLICATE_LIB_OK = "TRUE"
$env:OMP_NUM_THREADS = "4"
```

Without the first, indexing **segfaults** — exit code `-1073741819` (`0xC0000005`, access
violation) the moment faiss and torch are both live in one process, each carrying its own
`libiomp5md.dll`. `bean_mill.py` sets `KMP_DUPLICATE_LIB_OK` itself as a safety net; the MCP
subprocess gets both injected by `espresso_menu.py`.

### 1.2 Keep artifacts out of your home directory and out of the repos

```powershell
$env:CODENIB_HOME = "C:\Users\BIT\Coding\CodeNib-Learning\CodeNib-Replication\nibhome"
```

`CODENIB_HOME` redirects the whole index root. By default indexes go to
`~/.codenib/repositories/<slug>-<sha256[:12]>/indexes/` — already outside the repository,
which is good design, but redirecting keeps everything in one deletable folder.

**One caveat found by watching, not by reading the docs:** during graph construction CodeNib
writes a patched `tsconfig` *inside* the TypeScript repository
(`<repo>\.tsconfig.scip.json`). It cleans up after itself — verified, `git status` on the
target repo was clean afterwards — but a crash at the wrong moment would leave it behind.

---

## 2. Target repositories

Two private repos were used here (`Leadpipe_CRM`, `SalesRabbit_automation`, both gitignored
by the parent folder). Substitute your own and rewrite `order_book.py`. What matters is that
you pick **one small and one medium repo**, because repository scale turns out to be the
variable that decides the sign of the entire result.

| | SalesRabbit_automation | Leadpipe_CRM |
|---|---:|---:|
| files on disk | 9,524 (173.8 MB) | 20,301 (307 MB) |
| **real source files** | **33** (`.ts` in `src/`) | **249** (py + ts/tsx) |
| `L2` chunks (callables) | 192 | 1,412 |
| `L0` chunks (files) | 24 | 216 |

Raw file counts are meaningless: 6,032 of SalesRabbit's TS/JS files are `node_modules`, and
8,558 of Leadpipe's 8,693 "backend Python files" are `backend/.venv`. Count what the chunker
counts.

**Safety, non-negotiable:** exclude `.env`, `node_modules`, `dist`, `.venv`. CodeNib's
`DEFAULT_IGNORED_DIRS` covers the directories, and `repo_walk.py` mirrors that list verbatim
so both arms see an identical file universe — if the control agent could grep `node_modules`
and CodeNib could not, the comparison would be garbage. Verify the count matches:

```powershell
nibenv\Scripts\python.exe -c "import repo_walk, pathlib; print(len(list(repo_walk.readable_source_files(pathlib.Path(r'<repo>')))))"
```

Expected `33` for SalesRabbit — the same number the chunker reports.

Note that `DEFAULT_IGNORED_DIRS` is only ever matched against **directory** names, so a
`.env` *file* is not filtered by it. In practice the chunker only ingests files whose
extension maps to a supported language, so `.env` never enters the pipeline — but verify
rather than assume (step 3.5).

---

## 3. Build the indexes

### 3.1 Why not `codenib index`

Use `bean_mill.py`. It drives the **identical** code path the CLI uses — same
`IndexBuilderRegistry`, same `register_default_builders()`, same `IndexCompiler.compile_repo`
— and adds exactly two arguments the CLI does not expose:

```
embedding_batch_size, embedding_max_seq_length
```

`register_default_builders()` already accepts both. `codenib index` just never passes them
through. With CLI defaults, indexing a **33-file** repository had not finished after 45
minutes; with `--batch-size 4` it took **212 seconds**. That is at least a 13× difference
behind a parameter you cannot reach from the command line.

### 3.2 Commands that worked

```powershell
# small TypeScript repo — 33 files
nibenv\Scripts\python.exe bean_mill.py "..\SalesRabbit_automation" `
  --views bm25,vector,symbol_graph --batch-size 4 --threads 4 `
  --report index_salesrabbit.json

# medium Python+TS repo — 249 files
nibenv\Scripts\python.exe bean_mill.py "..\Leadpipe_CRM" `
  --views bm25,vector,symbol_graph --batch-size 8 --threads 4 --max-seq-length 512 `
  --report index_leadpipe.json
```

### 3.3 Checkpoint — indexing

| repo | view | status | build time | index size |
|---|---|---|---:|---:|
| SalesRabbit (33 files) | `bm25` | fresh | **0.45 s** | 185.2 KB |
| | `vector` | fresh | **209.09 s** | 1,714.3 KB |
| | `symbol_graph` | **failed** | 2.08 s | — |
| | **total** | | **212.1 s** | **2.68 MB** |
| Leadpipe (249 files) | `bm25` | fresh | **0.95 s** | — |
| | `vector` | fresh | **1,924.11 s (32.1 min)** | — |
| | `symbol_graph` | **failed** | 0.19 s | — |
| | **total** | | **1,926.8 s** | **20.3 MB** |

Index size scales almost perfectly linearly: **~85 KB per source file** on both repos. The
dense view is **>99.9%** of build time; the lexical view is effectively free in both time and
space — worth remembering, since lexical is the only view a default install gives you.

### 3.4 The two knobs, and why you cannot copy one repo's settings to another

This is the part I got wrong and had to be corrected by measurement.

An isolated embedding benchmark on SalesRabbit chunks:

| threads | `max_seq_length` | chunks | seconds/chunk |
|--------:|-----------------:|-------:|--------------:|
| 4 | 512 | 32 | **1.54** |
| 4 | 8192 | 8 | 2.06 |
| 1 | 512 | 8 | 2.52 |

Sequence length barely mattered — SalesRabbit's TypeScript chunks are ~400 tokens and
transformers pad to the longest item *in the batch*, never approaching the 8192 ceiling. The
culprit was **batch size**: sentence-transformers defaults to 32 and sorts longest-first, so
batch 0 packs the 32 largest chunks together. That produced a 6.9 GB working set on a 15.3 GB
machine and pure swap-thrash.

Then Leadpipe falsified that conclusion:

| attempt | batch | `max_seq_length` | outcome |
|---|---:|---:|---|
| 1 | 4 | model default (8192) | **abandoned** — 5.5 GB working set, 0.74 GB free, 0/353 batches done |
| 2 | 4 | 2048 | **abandoned** — no thrashing, but a steady ~3 batches/min → ~100 min remaining |
| 3 | 8 | **512** | **worked**, 32.1 min |

Leadpipe's Python chunks hit the 300-line chunk ceiling (`vapi_agent_config.py` is 1,854
lines), so there the sequence cap dominates. **Both knobs matter and which one dominates
depends on the chunk-size distribution of your repository.** Start at `--batch-size 8
--max-seq-length 512` and only relax it if you have RAM to spare.

The quality cost of `--max-seq-length 512` is real and should be stated: ~50–60 lines of
code, so a long function is embedded from its signature, docstring, and opening body only.
That is usually the most identifying part, but it is a deviation from anything the paper
evaluated. Step 4 exists to check whether it hurt.

### 3.5 `symbol_graph` will fail — expect it

```
ERROR  scip-typescript not found. Run make scip-typescript-tool ...
ERROR  Failed to build symbol_graph: symbol graph builder returned no graph
```

The structural view needs external SCIP indexer binaries (`scip-typescript`, `scip-python`)
that `pip install codenib[graph]` does not provide, plus a working `npm` on `PATH` — which on
Windows is a PowerShell shim, not an exe the subprocess can find. It failed on **both**
languages.

**Consequence you must carry into the results:** the treatment arm runs with two of three
views, so `dependency_subgraph`, `lsp_definition`, `lsp_references`, and `lsp_route` are
exposed by MCP but can never return anything. Four of nine tools are pure schema overhead.
This is the clearest way the numbers here are *unfair to CodeNib*, and it is not a choice —
the published package cannot build the view.

The MCP server reports this honestly: `capabilities={'sparse_search': True, 'dense_search':
True, 'hybrid_search': True}`.

### 3.6 Secret-leak check — run it before any agent sees the index

Promised in the log, run against the built artifacts:

- extracted **46** values of length ≥ 12 from `SalesRabbit_automation/.env`
- scanned all **16** index artifact files byte-wise for each value
- **result: no `.env` secret value appears in any index artifact**

Also grep the visible file set. The only hits should be *variable names*
(`process.env.JOBBER_CLIENT_SECRET`, `credentials.private_key`), never values.

---

## 4. Verify retrieval before spending any tokens

Truncating the embedding window 4× could plausibly have wrecked retrieval. Test it against
ground truth *before* running agents, or you will spend two hours measuring a broken index.

```powershell
nibenv\Scripts\python.exe -c "from espresso_menu import EspressoMenu; ..."   # or use candidate_tray.py
```

Checkpoint — `search_semantic`, behavioral queries, Leadpipe (249 files), top-5:

| query | expected file | rank |
|---|---|---:|
| "normalize phone number to E164 format" | `backend/app/core/phone.py` | **1** |
| "fuzzy match misspelled city name" | `backend/app/services/city_matching.py` | **1** |
| "translate postgres constraint violation to readable message" | `backend/app/core/db_errors.py` | **1** |
| "send sms via twilio provider" | `backend/app/integrations/twilio_client.py` | **1** |
| "decide next action ask field or return complaint json" | `backend/app/ai/decision_engine.py` | **1** |

**5/5 at rank 1**, on pure behavioral descriptions, across 249 files, after a 4× truncation of
the embedding window on CPU. Whatever the token accounting says later: the dense view does
the job it claims to do.

Two properties that matter downstream:

1. Results carry **absolute** filesystem paths, not repository-relative ones — a mild wart
   given the paper makes repo-relative addressing a design centrepiece (§4.1). The scorer
   normalizes and suffix-matches.
2. Every result embeds the **full function body**. Excellent evidence, potentially expensive
   in tokens. This is the mechanism behind most of the tool-swap arm's cost.

---

## 5. Model endpoint

Any OpenAI-compatible chat endpoint with tool calling works; `brew_kit.py` posts to
`https://api.cerebras.ai/v1/chat/completions` over plain `urllib`. Store the key **outside
both git repos**:

```powershell
nibenv\Scripts\python.exe cafe.py --api-key-file C:\path\outside\repo\cerebras.key ...
# or
$env:CEREBRAS_API_KEY = "csk-..."
```

Three failures cost more time than everything else in setup, and each error message pointed
the wrong way:

| symptom | actual cause | fix |
|---|---|---|
| **HTTP 403**, Cloudflare error 1010, but `GET /v1/models` works from PowerShell | Cloudflare bans `User-Agent: Python-urllib/3.12` | send any ordinary UA (`brew_kit.py` sends `codenib-replication/0.1`) |
| **HTTP 401 "Wrong API Key"** with a correct key | PowerShell 5.1 `Set-Content -Encoding utf8` writes a **BOM**; Python read `\ufeffcsk-...` | read with `encoding="utf-8-sig"` (`cafe.py` does) |
| **HTTP 402 "Payment required"** on every model | key authenticates, account has no inference quota | different key |

The 401 is a pure Windows trap that could not occur in the paper's Linux environment.

**Rate limits shape the run.** Free tier, read off the response headers: **5 requests/minute,
150/hour, 2,400/day; 30,000 tokens/minute, 1,000,000/day.** Requests-per-minute binds — a
16-turn trajectory is 16 requests, so one run cannot finish faster than ~3 minutes.
`PourRate` in `brew_kit.py` tracks a rolling 60-second window of both request count and token
spend and sleeps before it would breach either. Set it to your tier:

```
--requests-per-minute 5 --tokens-per-minute 30000
```

---

## 6. Freeze the candidates (`C₁₀`)

The paper requires the candidate blocks be **frozen** and byte-identical across `eager` and
`compact`. Nothing is retrieved during a run; CodeNib appears here purely as an *offline*
source.

```powershell
nibenv\Scripts\python.exe candidate_tray.py `
  --codenib nibenv\Scripts\codenib.exe `
  --codenib-home $env:CODENIB_HOME `
  --out candidates.json
```

This connects to `codenib mcp` **once** and calls
`search_semantic(query=issue, top_k=10, level="l2")` per task. The MCP tool already defaults
to `top_k=10, level="l2"` — literally the paper's `C₁₀` of `L2` blocks.

**Checkpoint: every task must print `froze 10 L2 blocks`.** The first implementation split
the concatenated tool output by counting braces and produced 10, 8, **0**, 10, 4, 5, 8 blocks
— the brace counter was tripping over `{` and `}` inside the code content itself. MCP returns
one content block per result, so parse each block as its own JSON document (`serve_blocks()`).
Had those per-task counts not been printed, `lp-dberror` would have run with **zero**
candidates and eager would have been reported as a failure.

Diagnostic worth running: does `C₁₀` even contain the answer?

| task | target rank in `C₁₀` | rendered `C₁₀` size |
|---|---:|---:|
| `lp-phone` | 1 | ~1,619 tokens |
| `lp-city` | 2 | ~2,241 |
| `lp-dberror` | 1 | ~2,576 |
| `lp-sms` | **absent** | ~1,662 |
| `lp-decision` | 1 | ~4,245 |
| `sr-hmac` | 1 | ~1,508 |
| `sr-loop` | 1 | ~3,578 |
| `sr-slot` | 1 | ~1,848 |

**7/8.** `lp-sms` is instructive: the distilled keyword probe ("send sms via twilio provider")
put the target at rank 1, but the full behavioral *question* does not retrieve it at all.
**Long natural-language questions make worse embedding queries than distilled ones** — a real
retrieval caveat that is invisible unless you check.

Note the implied cost: `C₁₀` is 1.5k–4.2k tokens, and eager re-charges it on **every turn**.

---

## 7. Run the arms

```powershell
# tool-swap experiment (not a paper arm)
nibenv\Scripts\python.exe cafe.py --menus control,codenib `
  --model gemma-4-31b --api-key-file <key> `
  --codenib nibenv\Scripts\codenib.exe --codenib-home $env:CODENIB_HOME `
  --out results_toolswap

# the paper's own arms
nibenv\Scripts\python.exe cafe.py --menus eager,compact `
  --candidates candidates.json `
  --model gemma-4-31b --api-key-file <key> `
  --out results_paperarms
```

What is held fixed across all four arms: system prompt, 16-turn cap, temperature 0, answer
format, model, repository, file universe, and token accounting. `Barista` does not know which
menu it holds — it calls `menu.schemas()` and `menu.serve()`. Swapping `FilterMenu` for
`EspressoMenu` changes the tool set and **nothing else**.

| arm | tools | opening history | rewrite |
|---|---|---|---|
| `control` | `grep`, `read_file` | `[S, Q]` | never |
| `codenib` | 9 × `codenib mcp` | `[S, Q]` | never |
| `eager` | `grep`, `read_file` | `[S, Q‖C₁₀]` | never |
| `compact` | `grep`, `read_file` | `[S, Q‖C₁₀]` | **once**, after first successful read |

**Token accounting is the paper's (§4.3):** provider-reported `prompt_tokens` summed over
*every* model invocation in the trajectory, so retained history is re-charged on each turn it
reappears. Per-invocation counts and full transcripts land in `results_*/transcripts/` so the
totals are auditable rather than trusted.

**The compaction transition (Eq. 4)** fires at the invocation whose completed tool batch first
contains a *successful* read. History is replaced with `[S, Q‖D]` where `D` is exactly three
things: deduplicated read paths, the latest successful read **in full**, and the first **600
characters** of the latest nonempty assistant message. Deterministic, no summarizer.
`Receipt.compacted_at_turn` records when it fired.

Two behaviours to verify rather than assume:

- `compacted_at_turn` is **0 for every eager run** and non-zero for compact runs that read a
  file.
- On `lp-decision`, eager and compact produce **byte-identical** results (4,986 tokens, 1
  turn, 0 tool calls). That is correct, not a bug — the agent answered directly from `C₁₀`,
  no read ever succeeded, so the rewrite never fired. Compact degenerates to eager exactly as
  Eq. 4 specifies.

### Scoring

Strict and mechanical: the agent must emit a `FILES:` line, and the run counts as correct only
if a cited path suffix-matches a ground-truth path. No partial credit, no human judgement.

Questions are phrased **behaviorally** — describing a symptom, never naming the file or
function. A question containing the filename is answerable by `ls`. Ground truth was
confirmed by reading each target file *before* the question was written, and each target
symbol is defined in exactly one place so the answer is unambiguous.

---

## 8. Aggregate

```powershell
nibenv\Scripts\python.exe tasting_notes.py results_*\receipts.json --out RESULTS_ALL_ARMS.md
```

### Checkpoint — the headline table (32 runs)

| arm | total tokens | aggregate | median | mean turns | found |
|---|---:|---:|---:|---:|---:|
| control (`grep`+`read_file`) | 98,153 | 100% | 100% | 5.4 | 7/8 |
| codenib mcp (tool swap) | 97,659 | 99.5% | 114.3% | 2.6 | 8/8 |
| eager | 70,366 | 71.7% | 114.4% | 2.4 | 8/8 |
| **eager + compact** | **42,172** | **43.0%** | **70.8%** | 2.6 | **8/8** |

Split by repository — **this is the row that explains everything else**:

| | control tokens | codenib | eager | **compact** |
|---|---:|---:|---:|---:|
| **Leadpipe (249 files), 5 tasks** | 87,325 | 71.8% | 44.1% | **32.3%** |
| **SalesRabbit (33 files), 3 tasks** | 10,828 | 323.0% | 294.4% | **129.3%** |

On Leadpipe, compact uses **32.3%** of grep/read tokens — a 67.7% saving, inside the paper's
claimed 50–87% band. On SalesRabbit **every arm loses**, including the paper's schema-free
ones.

Determinism check: at temperature 0, re-runs reproduced token counts **exactly** (`sr-hmac`:
3,531 control, 14,480 treatment, twice). These are not noisy single samples — but they are
single trajectories per condition. The paper bootstraps over 100 snapshots; 8 tasks cannot
support a confidence interval, so claim effect size and direction, not significance.

---

## 9. Troubleshooting, in the order these actually bit

| symptom | cause | fix |
|---|---|---|
| exit code `-1073741819` mid-index | torch + faiss each load `libiomp5md.dll` | `KMP_DUPLICATE_LIB_OK=TRUE` |
| index never finishes on a tiny repo | batch 32 × longest-first packing → swap-thrash | `--batch-size 4` (small chunks) or `8 --max-seq-length 512` (large chunks) |
| working set spikes to ~6.9 GB | same | same |
| `codenib doctor` shows `[MISSING] FAISS` etc. | installed bare `codenib` | reinstall with `[semantic,graph,mcp]` |
| `symbol_graph` fails | external SCIP binaries absent | none available from pip; proceed with 2 views and disclose it |
| HTTP 403 Cloudflare 1010 | `Python-urllib` User-Agent | set any ordinary UA |
| HTTP 401 with a correct key | UTF-8 **BOM** from PowerShell `Set-Content -Encoding utf8` | read key with `utf-8-sig` |
| HTTP 402 | no inference quota on the account | different key |
| arm fails with an **empty** error string | `concurrent.futures.TimeoutError` stringifies to `""` — the MCP server was still loading the 768-dim embedding model | connect budget raised to 900 s; always print `type(error).__name__` |
| runs are slow and re-load the model each time | a fresh `EspressoMenu` per run spawns a new `codenib mcp` process | cache one menu per arm, reconnect only when the repository changes |
| `AttributeError: inputSchema` | MCP Python SDK v2 renamed it to `input_schema` | handle both spellings (`tool_parameters()`) |
| eager reported as a total failure on one task | `C₁₀` parsed as 0 blocks (brace-counting bug) | parse each MCP content block as its own JSON; print per-task counts |

---

## 10. Disclosures to carry into any write-up

Two of these three favour the treatment arm, so state them up front.

1. **MCP observations are capped at 12,000 characters.** `search_semantic` returns full
   function bodies; on Leadpipe those get long. **This makes the treatment arm look better
   than it is** — uncapped, its token counts would be higher. The control arm has comparable
   caps (40 grep hits, 400 lines per read), but the treatment arm is the one hitting its
   ceiling.
2. **The treatment arm runs with 2 of 3 views.** Four of nine tools can never return
   anything while occupying schema tokens on every turn. **This is unfair to CodeNib**, and
   it is forced by the packaging, not chosen.
3. **Both arms see an identical file universe** — verified: 33 visible files in SalesRabbit,
   matching the chunker's own count; 249 in Leadpipe.
4. **Single trajectories per condition**, temperature 0, exactly reproducible. No confidence
   intervals are claimed.
5. **The aggregate tie in the tool-swap arm (97,659 vs 98,153) is a coincidence**, being the
   sum of large effects cancelling out. Do not quote "token-neutral" from it. The median of
   114% is the defensible summary.

---

## 11. What to run next, in order of what would most change the conclusion

1. **Trim the tool surface to three tools** (`search_semantic`, `search_bm25`,
   `get_manifest`) and re-run. The nine-tool surface costs a measured **~875 tokens/turn** in
   schemas and demonstrably invites redundant searching — on `lp-sms` the agent ran four
   searches across four different tools, used *fewer* turns than control, and still cost
   2.4×. Prediction: most of the SalesRabbit penalty disappears.
2. **Get a structural view** — install `scip-python` / `scip-typescript` and give the four
   dead tools something to do.
3. **More tasks, with error bars.** Eight tasks is enough to show a large effect and not
   enough to estimate one.
4. **Then Q4** — incremental maintenance, which needs the independent rebuild baseline that
   was out of scope here.

---

## Files in this folder

| file | what it is |
|---|---|
| `BUILD_LOG.md` | the honest running log — every dead end, in order |
| `PAPER_ARMS.md` | what the paper's arms actually are, and how the tool-swap arm differs |
| `RESULTS.md` | measured results, both parts, with interpretation |
| `RESULTS_ALL_ARMS.md` | generated four-arm table |
| `REPRODUCE.md` | this file |
| `brew_kit.py` | harness: `Roast`, `Order`, `Pull`, `Receipt`, `Menu`, `Barista`, `PourRate` |
| `filter_menu.py` | control arm — `grep` + `read_file` only |
| `espresso_menu.py` | treatment arm — tools pulled live from `codenib mcp` over stdio |
| `repo_walk.py` | shared file-visibility policy, mirrors `DEFAULT_IGNORED_DIRS` |
| `order_book.py` | the eight tasks and their verified ground truth |
| `candidate_tray.py` | freezes `C₁₀` into `candidates.json` |
| `bean_mill.py` | indexer that exposes the two knobs the CLI hides |
| `cafe.py` | runner for all four arms |
| `tasting_notes.py` | aggregates receipts into the results table |
| `results_*/` | receipts and full per-run transcripts |
