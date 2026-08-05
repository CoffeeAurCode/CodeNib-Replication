# CodeNib Replication — Build Log

A running, honest log of replicating parts of *CodeNib: A Multi-View Data System for
Serving Repository Context to Coding Agents* (arXiv:2607.25431v1, Yu et al., UC San Diego).

Rules I set for myself before starting:

- Measure, never estimate. If a number is computed rather than observed, it gets labelled.
- A result that contradicts the paper is the interesting result. Do not massage it.
- Nothing destructive to the machine or to the two target repos. Index artifacts live
  outside the repos, and no agent gets a write tool.
- Log the dead ends too. The dead ends are the actual experience.

---

## Session 1 — 2026-08-04

### 0. Getting the paper open at all

First friction, and it is a stupid one: the `Read` tool wanted `pdftoppm` (poppler) to
rasterize PDF pages, which is not installed on this Windows box. Rather than install a
system-wide binary for a one-off, I pulled the text out with `pypdf` in a throwaway `uv`
environment:

```
uv run --with pypdf python -c "...extract_text()..."
```

23 pages of extractable text (the tool had reported 52, which I assume counts rendered
page images differently). Layout is mangled — the two-column ACM template interleaves
badly, and figure labels land as word salad — but the body prose came out clean enough
to read precisely, which is all I needed. Text extraction was the right call here: I
wanted definitions, not figures.

### 1. What the paper actually says (the two things I was asked to extract)

I deliberately skipped Q4 (incremental maintenance, the 8.7x graph / 25.4x vector update
speedups). Those numbers are conditional on an *offline independent rebuild* matching the
incrementally-patched output, and that rebuild baseline is exactly the expensive thing I
was told not to reproduce on pass one. Noting for the record so future-me does not think
I forgot: the speedups are reported only on 15/33 (graph) and 28/31 (vector)
source-changing transitions — i.e. **fewer than half the graph transitions even qualify
for the headline number.** That is a much weaker claim than "8.7x faster updates" sounds.

#### 1a. What counts as a "view"

The unit underneath everything is a **source unit**, extracted from one immutable commit
`c` via tree-sitter:

```
u = <p, r_s, r_e, l, tau, x, s>
```

path, start line, end line, **granularity**, node type, source text, optional resolved
symbol. Granularity is a three-level hierarchy and this is the part that matters:

| Level | What it is |
|-------|-----------|
| `L0`  | a whole file |
| `L1`  | a type-like scope (class, struct, interface) — a language may omit this |
| `L2`  | a **callable definition** (function / method) |

A **view** is a materialized index over those source units. There are exactly three:

1. **Lexical view `V_lex`** — BM25 postings and/or trigram (Zoekt) records over
   identifiers, paths, comments, and raw source text.
2. **Dense view `V_dense`** — embeddings of `L0` *or* `L2` units, each carrying a mapping
   back to its source range.
3. **Structural view `G_c`** — a symbol graph: typed containment and relationship edges
   between files, scopes, and definitions, plus persisted occurrence records where the
   backend (SCIP/LSP) supplies them.

A **manifest** `M_c = <c, V_lex, V_dense, G_c, K_c>` links the three, recording per-view
profile (language, backend, schema, embedding model, options), artifact status, and
capabilities. Crucially the manifest is *not* a storage engine — the three views have
genuinely different physical layouts. What unifies them is that every result is emitted as
an address `<p, r_s, r_e, tau>`, i.e. repository-relative path plus source range. Range
containment is how an `L2` hit gets aligned to its enclosing `L0` file. Backend-internal
IDs never escape.

**My read:** "view" here is used in the strict database sense — a materialized view over
base data, where the base data is a commit. That framing is the paper's actual
contribution, more than any individual number. The reason it works is the shared address
space, not the shared storage.

#### 1b. What the "selected context policy" actually selects

This is the part I most expected to be misunderstood, including by me, and reading it
carefully was worth it. **The context policy is not a retrieval algorithm.** It is a
policy over what sits in the prompt history. Section 7.4 defines exactly three arms, and
they *share the same tools, same budget, same 16-turn cap, same model, same temperature
(0), same issue text, and same answer format.* Only the prompt history differs.

Let `C_10` = the frozen top-10 embedding-ranked **`L2`** code blocks (Qwen3-Embedding-0.6B).

| Arm | History at start | Rewrite? |
|-----|------------------|----------|
| **grep/read** | `[S, Q]` | never |
| **eager** | `[S, Q, C_10]` | never |
| **eager + compact** | `[S, Q, C_10]` | **once**, after the first successful read |

The compaction transition (Eq. 4) is deterministic and invokes no summarizer. At
invocation `j` — the one whose completed tool batch first contains a successful read — the
history `[S, Q||C_10, e_1:j]` is rewritten to `[S, Q||d_j]`, where the "direction seed"
`d_j` is exactly three things:

1. deduplicated read paths,
2. the latest successful read result **in full**,
3. a bounded prefix of the latest nonempty assistant message — **the first 600
   characters**, that is it.

Everything else (`e_1:j`, the whole exploration transcript) is thrown away. Later
invocations append normally onto that new fixed prefix.

**So where does the 50–87% saving come from?** Two separate mechanisms, and the paper is
careful to separate them where I would have conflated them:

- *Candidate injection* (grep/read → eager): the agent no longer has to burn turns
  discovering files, because ten ranked `L2` blocks are already in the prompt.
- *Retention* (eager → compact): a one-time history truncation. Only the eager/compact
  contrast isolates this, because those two receive identical candidates.

Two details I want on the record because they undercut a naive reading of the headline:

- **Compaction is not uniformly dominant.** Compact/Eager token usage ranges from
  **123.3% for Claude Haiku 4.5** (compaction made Haiku *worse*) to 27.9% for Gemma. The
  rule in Sec. 4.3 selects **Eager** for Haiku and Compact for everyone else.
- **The "50–87%" is not one number.** Per model the selected arm uses 49.9, 45.1, 44.8,
  12.9, and 35.8% of paired grep/read tokens. The 87% saving is Gemma 4-12B; Haiku's is
  50.1%. Baseline volume itself spans 25.9k–159.7k tokens per query, which is why they
  normalize.

Quality gate: a policy "preserves localization" if the lower bound of the paired 95%
interval on ΔAnswerRecall@5 vs grep/read is ≥ −0.05. That is a reporting threshold the
authors explicitly decline to call an equivalence test. AnswerRecall@5 scores the first
five deduplicated source spans committed in the final answer; an answer with no usable
in-scope span scores zero.

**Opinion:** the honesty here is unusually good for a systems paper. They repeatedly say
what a match does *not* prove ("a match says nothing about characters, end ranges, hover
text..."), and they exclude non-matching transitions from conditional speedups instead of
quietly averaging them in. I am more inclined to trust the numbers because of how narrow
the authors made the claims.

#### 1c. What this means for my replication design

A problem, and it is worth stating plainly before I write any code. The task I was given
says the treatment agent is the same loop with **only the tool set changed** —
`grep`/`read_file` swapped for `codenib mcp` tools. That is a perfectly valid experiment,
but it is **not the paper's Q5 experiment.** The paper's arms never change tools. So
whatever number I get is measuring *tool substitution*, whereas 50–87% measures *prompt
construction*. If my saving comes out at 20%, the honest conclusion may be "these are
different experiments" rather than "the paper is wrong." Flagged to the user; see decision
below.

### 2. Environment reconnaissance (before installing anything)

| Fact | Value | Consequence |
|------|-------|-------------|
| OS | Windows 11, PowerShell | Paper's environment is Linux; expect friction |
| CPU | AMD Ryzen 5 7530U | Paper used 2x Xeon Gold 5416S |
| RAM | 15.3 GB | Fine for these repo sizes |
| GPU | **none** (no `nvidia-smi`) | Paper used an H100 80GB. Embedding runs on CPU. |
| Free disk | 43.3 GB | Enough, but I will measure index size anyway |
| System Python | **3.14.2** | Risk: `faiss-cpu` / `tree-sitter` wheels often lag. `codenib` needs >=3.10 |
| `codenib` on PyPI | v0.1.0, links to `github.com/sysevol-ai/CodeNib` | Verified it is the real package, not a name-squat |
| API keys in env | **none** | Blocks the agent experiment |

Decision: I will **not** install into system Python 3.14. An isolated `uv` venv pinned to
**Python 3.12** gets me the best wheel coverage and keeps the machine clean — nothing
installed globally, and the whole thing is deletable as one directory.

No GPU is the biggest deviation from the paper. It does not affect token counts (the thing
I am actually measuring) but it will make indexing wall-clock times incomparable to theirs.
I will report mine as absolute costs on this hardware, not as a comparison.

### 3. The target repos are smaller than they look

Raw file counts are misleading because of vendored dependencies:

| Repo | Files on disk | Real source | Notes |
|------|--------------|-------------|-------|
| `SalesRabbit_automation` | 9,524 files / 173.8 MB | **32 `.ts` files in `src/`** | 6,032 of the TS/JS files are `node_modules`; 28 more are build output in `dist/` |
| `Leadpipe_CRM` | 20,301 files / 307 MB | **~250 files** (`backend/app` 54 py, `backend/tests` 29 py, `scripts` 18 py, `frontend` 105 ts/tsx, `e2e` 7, `tests` 5) | 8,558 of the 8,693 "backend python files" are `backend/.venv` |

**This matters for the experiment.** The paper's savings come from repos where discovery
is expensive. In a 32-file `src/`, a control agent's `grep` is cheap and may just *find the
file immediately* — which would compress the measurable gap toward zero for reasons that
have nothing to do with CodeNib being wrong. I will note this as a scope limitation rather
than pretend the repos are representative. Leadpipe at ~250 real files is the more
informative of the two.

**Safety flag raised here:** `SalesRabbit_automation/.env` exists. Indexing it would push
live credentials into an embedding index and, worse, potentially into an LLM prompt via a
tool observation. Excluding `.env`, `node_modules`, `dist`, and `.venv` from indexing is
non-negotiable and I am treating it as a default rather than a question. Same reason I
will grep the built index for secret-shaped strings before any agent touches it.

### 4. Decisions taken (after asking)

I stopped and asked rather than guessing, because guessing wrong on the experiment design
means throwing away the whole measurement run. Answers:

1. **Model:** a Cerebras free-tier key. Stored in the scratchpad, **outside both git
   repos**, so it cannot be committed by accident. It is never written into code, into
   this log, or into any file under `CodeNib-Learning/`.
2. **Design:** tool-swap only, exactly as specified — two arms, no paper-faithful eager
   arm. Written up separately in `PAPER_ARMS.md`, which explains what the paper's arms are
   and precisely how my experiment differs from them.
3. **Sandbox:** isolated venv, artifacts outside the repos.

### 5. Getting Cerebras to answer at all — three failures in a row

This ate more time than it should have, and every failure was a *different* misleading
error. Worth writing down because the error messages actively pointed the wrong way.

**Failure 1: HTTP 403, Cloudflare error 1010.** Every POST rejected, but `GET /v1/models`
worked fine from PowerShell. Cause: Python's `urllib` sends
`User-Agent: Python-urllib/3.12`, and Cloudflare bans it outright. Setting any ordinary
User-Agent fixed it. Nothing to do with the key.

**Failure 2: HTTP 401 "Wrong API Key".** Now genuinely misleading, because the key *was*
correct. Cause: I had written the key to disk with PowerShell's `Set-Content -Encoding
utf8`, which on Windows PowerShell 5.1 writes **UTF-8 with a byte-order mark**. Python
then read `﻿csk-...` and sent a key with an invisible leading character. Fixed by
reading with `encoding="utf-8-sig"`. A perfect example of a Windows-specific trap that
would never appear in the paper's Linux environment.

**Failure 3: HTTP 402 "Payment required to access this resource."** All three models
(`gemma-4-31b`, `gpt-oss-120b`, `zai-glm-4.7`) return this. The key authenticates
correctly — we are past 401 — but the account has **no inference quota**.

**This is a hard blocker on steps 3–5.** Indexing does not need it, so I carried on with
step 2, but there is no measurement run without a working model endpoint. Raised to the
user.

Silver lining on model choice: the tier lists **`gemma-4-31b`**, and the paper's largest
saving (87%, i.e. 12.9% of grep/read tokens) was on **Gemma 4-12B**. Same family, larger
size. If that key gets quota, it is a better comparison point than I expected.

### 6. Installing CodeNib

`uv pip install codenib` into the pinned 3.12 venv: **8.3 seconds, 24 packages.** Pleasantly
small. But then `codenib doctor` — which is a genuinely well-built command and immediately
justified running it before anything else — showed why:

```
core (required)      all OK
semantic (optional)  [MISSING] sentence-transformers, [MISSING] FAISS
graph (optional)     [MISSING] igraph, [MISSING] protobuf
agent (optional)     [MISSING] LiteLLM
mcp (optional)       [MISSING] MCP SDK
```

**The default install gives you exactly one of the paper's three views.** Lexical only. No
dense view, no structural view, and — critically for step 4 — no MCP. If I had trusted the
default and gone straight to indexing, I would have benchmarked a BM25 wrapper and called
it CodeNib.

Installed `codenib[semantic,graph,mcp]`: **102.7 seconds**, 55 more packages, pulling
torch (116 MiB), scipy, faiss-cpu, transformers, sentence-transformers. Venv went from
small to **863.2 MB**. Second `doctor` run: everything OK except LiteLLM, which I do not
need since I am writing my own agent loop.

I skipped the `zoekt` extra deliberately — it shells out to a Go binary I do not have, and
Zoekt is optional in the paper's own `full` preset. So my lexical view is BM25 only.

### 7. Supervising before pointing it at real repos

Two things I wanted to know before letting a third-party tool loose on the user's code.

**Where does it write?** Read `codenib/paths.py`. Indexes go to
`~/.codenib/repositories/<slug>-<sha256[:12]>/indexes/`, i.e. **outside the repository**,
keyed by a hash of the resolved repo path. There is a `legacy_repo_index_dir` that used
to write `.codenib_cache` *inside* the repo, but that is pre-0.1 and only read, never
written. Good design. Better still, `CODENIB_HOME` redirects the whole root — so I set it
to the scratchpad and nothing touches the user's home directory either.

**What does it read?** Read `codenib/repository_filters.py`. `DEFAULT_IGNORED_DIRS`
excludes `node_modules`, `.venv`, `venv`, `env`, `dist`, `build`, `target`, `vendor`,
`third_party`, `__pycache__`, `.git`, and more. That is a sensible list and it is applied
consistently across the chunker, the graph builder, and the incremental differ.

One thing I flagged and did **not** take on trust: `.env` appears in that set, but the set
is only ever matched against **directory** names (`dirs[:]` in the `os.walk`). A `.env`
*file* is not filtered by it. In practice the chunker only processes files whose extension
maps to a supported language, so `.env` should never be chunked — but "should" is not
"verified", and `SalesRabbit_automation/.env` contains live credentials. **I will grep the
built artifacts for the actual secret values before any agent is allowed near them.**
Planned regardless; noting it here so the check is on the record rather than implied.

### 8. Indexing, attempt 1: a segfault

```
codenib index SalesRabbit_automation --view bm25,vector,symbol_graph
```

Chunking worked and was fast — 33 files, **192 L2 chunks** (callables) and **24 L0 chunks**
(files). Note 33 files but only 24 L0 chunks; some files produce no file-level unit.

Then, at `Adding 24 code chunks to l0 vector store`, it died with exit code
**-1073741819 = 0xC0000005, an access violation.** A hard segfault, 248 seconds in.

Diagnosis: this is the classic Windows OpenMP collision. `torch` and `faiss-cpu` each ship
their own OpenMP runtime DLL, both get loaded into one process, and the duplicate
`libiomp5md.dll` corrupts state. The giveaway was in the log just above the crash —
faiss failing to load its AVX2 variant and silently falling back:

```
INFO:faiss.loader:Could not load library with AVX2 support due to:
ModuleNotFoundError("No module named 'faiss.swigfaiss_avx2'")
```

Fix: `KMP_DUPLICATE_LIB_OK=TRUE` and `OMP_NUM_THREADS=1`. That got it past the crash.

**Opinion:** this is not CodeNib's fault, it is the torch/faiss Windows packaging tax, and
any Python project combining those two hits it. But it is a real replication cost that the
paper's H100-on-Linux setup would never surface, and it is the kind of thing that stops a
student cold. Cost me one wasted 4-minute run plus diagnosis.

**The fix has a price.** `OMP_NUM_THREADS=1` pins embedding to a single thread, and on this
CPU that is slow: **117 seconds to embed 24 L0 chunks.** The L2 pass (192 chunks, 6
batches) is proportionally worse. So my indexing wall-clock numbers are going to be
pessimistic for two independent reasons — no GPU, and single-threaded to dodge a segfault.
I will report them as absolute costs on this machine and explicitly *not* compare them to
the paper's.

Embedding model, incidentally, is **`nomic-ai/CodeRankEmbed`**, not the paper's
`Qwen3-Embedding-0.6B`. Another deviation between the shipped package and the evaluated
system, and worth knowing when comparing retrieval quality.

### 9. Indexing, attempt 2: slow, and I think I know why

The OpenMP fix worked — no crash. But the run is *extremely* slow. Numbers from the live
run on a 33-file repository:

- Chunking: fast, seconds.
- L0 embedding (24 file-level chunks): **117 seconds**.
- L2 embedding (192 callable-level chunks, 6 batches): still running well past 30 minutes.

While waiting I read `codenib/index/embedding/vector_store.py` to understand the cost.
`_apply_max_seq_length` caps sequence length at the model's `max_position_embeddings`
**when no explicit cap is passed** — and for the nomic-bert-based CodeRankEmbed that is
**8192 tokens**. Combined with sentence-transformers' default batch size of 32, one batch
is 32 × 8192 tokens of full attention. On a laptop CPU pinned to a single thread by my own
segfault workaround, that is brutal. I watched the worker's working set peak at **6.9 GB**
on a 15.3 GB machine before falling back to ~1–3.4 GB.

The knob exists — `CodeVectorStore(max_seq_length=...)` — and the builder plumbs an
`embedding_kwargs` dict through to it. But **the `codenib index` CLI does not expose it.**
There is no `--max-seq-length` flag, even though the library logs a warning message that
literally references `--max-seq-length` as if some entry point offers it. So a CLI user on
CPU has no way to avoid the worst-case configuration.

**Opinion, and I think this is a fair criticism:** this is the single biggest usability gap
I have hit. The paper's evaluation ran on an H100 where an 8192-token window costs nothing
worth mentioning, so the default was never pressured. Ship the same default to a CPU-only
laptop — which is who `pip install codenib` reaches — and the first-run experience is a
30+ minute index of a *33-file* repository, with no flag to fix it. Two lines of argparse
would solve it.

I am recording this as a genuine replication finding rather than working around it
silently, because "the artifact is slower than the paper implies on the hardware most
readers have" is exactly the sort of thing a replication is for.

### 10. Building the two agents

Written while indexing ground away in the background. Both live in `CodeNib-Replication/`.
Coffee naming throughout, as requested, and no comments — the names carry the meaning.

| File | Role |
|------|------|
| `brew_kit.py` | Shared harness: `Roast` (model config), `Order` (a task), `Pull` (one model invocation), `Receipt` (measured result), `Menu` (tool-set interface), `Barista` (the agent loop) |
| `filter_menu.py` | **Control** arm — `grep` + `read_file`, nothing else |
| `espresso_menu.py` | **Treatment** arm — tools pulled live from `codenib mcp` over stdio |
| `repo_walk.py` | Shared file-visibility policy |
| `order_book.py` | The eight tasks with ground-truth answers |
| `cafe.py` | Runner; emits the results table |

Design decisions worth defending:

**The loop is genuinely identical across arms.** `Barista` knows nothing about which menu
it holds. It calls `menu.schemas()` to build the tool list and `menu.serve()` to execute a
call. Swapping `FilterMenu` for `EspressoMenu` changes the tool set and *nothing else* —
same system prompt, same turn cap, same temperature, same answer format, same model. That
is exactly the discipline the paper applies to its own arms, just along a different axis.

**Token accounting is provider-reported, per invocation.** Every model call appends a
`Pull` recording `prompt_tokens`, `completion_tokens`, the tool names requested, and the
serialized prompt length in characters. `Receipt.input_tokens` is the **sum of
`prompt_tokens` across every invocation in the trajectory** — which is the paper's
definition (§4.3: "sums provider-reported prompt and completion tokens over all model
invocations"). Retained history is therefore charged again every turn it reappears, exactly
as the paper insists. Full message transcripts are dumped to JSON per run so the count is
auditable rather than trusted.

**Fair file visibility.** `repo_walk.py` mirrors CodeNib's own `DEFAULT_IGNORED_DIRS`
verbatim. If the control agent could grep `node_modules` and CodeNib could not, the control
arm would look artificially expensive and the result would be garbage. Verified empirically:
the control agent sees **33** source files in SalesRabbit — the exact number CodeNib's
chunker reported. Leadpipe: 249.

**Safety properties of the control tools**, all verified by running them:
- `read_file` resolves the path and rejects anything not under the repository root.
  Confirmed: `../../../../Windows/System32/drivers/etc/hosts` → `path outside repository`.
- No write tool, no shell tool, no network tool. Neither agent can modify anything.
- `repo_walk.py` skips `.env*` files outright, on top of the directory policy.
- Ran a credential grep across the visible file set. The only hits are *variable names*
  (`process.env.JOBBER_CLIENT_SECRET`, `credentials.private_key`), never values. The actual
  secrets live in `.env`, which is excluded. So nothing sensitive can reach the model.

### 11. The eight tasks

Ground truth was confirmed by reading each target file first. I did not write a single
question whose answer I had not already verified, and I checked each target symbol is
defined in exactly one place so the correct answer is unambiguous.

Questions are phrased **behaviorally** — describing a symptom or a behaviour, never naming
the file or the function. This matches the paper's hardest query category and it is the
only phrasing that actually tests retrieval; a question containing the filename would be
answerable by `ls`.

| id | repo | question is about | ground truth |
|----|------|-------------------|--------------|
| `lp-phone` | Leadpipe | converting typed numbers to E.164 | `backend/app/core/phone.py` |
| `lp-city` | Leadpipe | fuzzy-matching misspelled city names | `backend/app/services/city_matching.py` |
| `lp-dberror` | Leadpipe | turning Postgres constraint errors into readable text | `backend/app/core/db_errors.py` |
| `lp-sms` | Leadpipe | handing an SMS to the provider | `backend/app/integrations/twilio_client.py` |
| `lp-decision` | Leadpipe | deciding to ask again vs emit the record | `backend/app/ai/decision_engine.py` |
| `sr-hmac` | SalesRabbit | verifying a webhook signature | `src/utils/hmac.ts` |
| `sr-loop` | SalesRabbit | stopping a bidirectional sync loop | `src/utils/loopPrevention.ts` |
| `sr-slot` | SalesRabbit | rounding a duration to even hours with a cap | `src/utils/slotCalculator.ts` |

Scoring is deliberately strict and mechanical: the agent must emit a `FILES:` line, and the
run counts as correct only if a cited path matches a ground-truth path by suffix. No
partial credit, no human judgement.

### 12. Indexing, attempt 3: I was wrong about the cause, and measuring proved it

Before working around the slowness I measured it, because my `max_seq_length` theory was a
theory. Isolated embedding benchmark on the same machine, same model, real code chunks:

| threads | `max_seq_length` | chunks | seconds/chunk |
|--------:|-----------------:|-------:|--------------:|
| 4 | 512 | 32 | **1.54** |
| 4 | 8192 | 8 | 2.06 |
| 1 | 512 | 8 | 2.52 |

**My hypothesis was wrong.** Sequence length barely mattered — because these chunks are
only ~400 tokens, and transformers pad to the longest item *in the batch*, not to
`max_seq_length`. The 8192 ceiling was never actually being reached. Threads gave a modest
~1.6x.

So the real culprit had to be **batch size**. sentence-transformers defaults to 32, and
sorts longest-first, so batch 0 packs the 32 largest chunks together. That is what produced
the 6.9 GB spike and the swap-thrash. The right knob was batch size all along.

And here is the thing: `register_default_builders()` **already accepts
`embedding_batch_size` and `embedding_max_seq_length`.** The library exposes exactly the
knob needed. The `codenib index` CLI just does not pass it through. So I wrote
`bean_mill.py`, which drives the identical code path the CLI uses — same registry, same
`IndexCompiler`, same `compile_repo` — and only adds `embedding_batch_size=4`.

**Result on `SalesRabbit_automation`, 33 source files:**

| view | status | build time |
|------|--------|-----------:|
| `bm25` | fresh | **0.45 s** |
| `vector` | fresh | **209.09 s** |
| `symbol_graph` | **failed** | 2.08 s |
| **total** | | **212.1 s** |

**Disk: 2,813,627 bytes = 2.68 MB** of index artifacts for 33 source files. Chunking
produced 192 `L2` (callable) chunks and 24 `L0` (file) chunks, 216 vectors total at 768
dimensions.

**212 seconds versus a run that had not finished after 45 minutes.** One parameter, at
least a 13x difference, and it is not reachable from the command line. I feel comfortable
calling that a packaging defect rather than a nitpick.

Lesson I want to keep: I nearly "fixed" this by capping sequence length, which would have
degraded retrieval quality for no speedup at all, and I would have believed it worked
because the batch-size change I *also* would have made was doing the real work. Measuring
the two independently is the only reason I know which one mattered.

#### The symbol graph does not build

`symbol_graph` failed on both attempts:

```
ERROR  scip-typescript not found. Run make scip-typescript-tool and use make active-scip-env for PATH.
ERROR  Failed to build symbol_graph: symbol graph builder returned no graph
```

The structural view needs an external SCIP indexer binary (`scip-typescript`, and
presumably `scip-python` for the other repo) that `pip install codenib[graph]` does not
provide, plus a working `npm` — which the subprocess could not find either, since npm on
this box is a PowerShell shim rather than an exe on `PATH`.

**So I have two of the paper's three views: lexical and dense. The structural view is
unavailable.** That is a real limitation on my treatment arm and I will not paper over it —
the `dependency_subgraph`, `lsp_definition`, `lsp_references`, and `lsp_route` tools are
exposed by MCP but have no graph behind them. The MCP server reports this honestly:
`capabilities={'sparse_search': True, 'dense_search': True, 'hybrid_search': True}`.

#### A transient write into the user's repository

Worth flagging, because I explicitly promised artifacts would stay out of the repos:

```
INFO  Writing patched tsconfig to
      C:\Users\BIT\Coding\CodeNib-Learning\SalesRabbit_automation\.tsconfig.scip.json
```

CodeNib writes a patched `tsconfig` **inside the repository** during graph construction. It
does clean it up — I verified afterwards that the file is gone and `git status` on that
repo shows nothing new. But it is a transient write into a user repo, and if the process
had crashed at the wrong moment it would have been left behind. Users with a strict
`.gitignore` or a pre-commit hook should know. Everything else went to `CODENIB_HOME`, as
documented.

#### Secret-leak check: clean

The check I promised in section 7, run against the built artifacts:

- Extracted **46** values of length >= 12 from `SalesRabbit_automation/.env`.
- Scanned all **16** index artifact files byte-wise for each value.
- **Result: no `.env` secret value appears in any index artifact.**

The chunker only ingests files with a supported source extension, so `.env` never enters
the pipeline. Verified rather than assumed.

### 13. The MCP surface, and whether the retrieval is actually right

New API key from the user; this one has quota. Free-tier limits, read straight off the
response headers: **5 requests/minute, 150/hour, 2,400/day; 30,000 tokens/minute,
1,000,000/day.** The requests-per-minute cap is the binding constraint — a 16-turn
trajectory is 16 requests, so one run cannot go faster than about three minutes. I added a
`PourRate` limiter to the harness that tracks a rolling 60-second window of both request
count and token spend and sleeps before it would breach either.

`codenib mcp` starts, loads the manifest, and exposes **9 tools**:

| tool | backed by a working view? |
|------|---------------------------|
| `search_semantic` | yes (dense) |
| `search_bm25` | yes (lexical) |
| `search_regex` | yes |
| `search_zoekt` | no (zoekt not installed) |
| `dependency_subgraph` | **no (graph failed)** |
| `lsp_definition` | **no (graph failed)** |
| `lsp_references` | **no (graph failed)** |
| `lsp_route` | **no (graph failed)** |
| `get_manifest` | yes |

One SDK friction point: MCP Python SDK v2 renamed `Tool.inputSchema` to
`Tool.input_schema`. Anything written against v1 examples breaks with an `AttributeError`.
Handled both spellings.

**Is the retrieved context actually right?** This was an explicit question, so I tested it
rather than assuming. Query: *"verify webhook signature hmac"* against the SalesRabbit
index. Top hit:

```
node_name: verifyJobberSignature
file:      src/utils/hmac.ts
lines:     3-13
score:     290.12
content:   <the full function body, including the crypto.timingSafeEqual call>
```

**That is exactly right** — the correct file, the correct function, precise line range, and
the full source inline. Ranks 2 and 3 are `PAYLOAD` and `SECRET` from the corresponding
test file, which is sensible neighbouring context. The dense view works.

Two observations that matter for the token measurement:

1. Results carry **absolute** filesystem paths, not repository-relative ones. My scorer
   normalizes and suffix-matches, so it handles this, but it is a mild wart given the paper
   makes repository-relative addressing a central design point (§4.1).
2. Every result embeds the **full function body**. That is great for answer quality and
   potentially expensive in tokens — a single `search_semantic` call returns several
   complete functions. This could easily make the treatment arm *more* expensive per tool
   call than a targeted `grep`. Which is precisely the sort of thing that only shows up when
   you measure instead of estimating.

### 14. First measured result

Smoke test, control arm, one task (`sr-hmac`), `gemma-4-31b`:

```
[sr-hmac] filter -> in=3531 out=140 turns=3 found=True
```

**3,531 input tokens.** The paper's grep/read baseline spans 25.9k–159.7k tokens per query.
Mine is roughly an order of magnitude smaller, and the reason is the one I flagged in
section 3: SalesRabbit has 33 source files. Discovery is *cheap* here. Three turns and the
agent had it.

This is the caveat that will shape the whole result. **The paper's savings come from making
expensive discovery unnecessary. If discovery is already cheap, there is little to save.**
I expect my numbers to be much less dramatic than 50–87%, and if so, that is a finding about
repository scale, not a refutation.

### 15. Two bugs in my own harness, and one honest diagnosis

**Bug 1: the espresso arm failed with an empty error message.** `[sr-hmac] espresso FAILED:`
and nothing after the colon. The MCP server log said `ServerContext ready`, so the server
was fine — the failure was on my side.

An empty exception string is itself the clue: `concurrent.futures.TimeoutError` stringifies
to `""`. My `open_for` used `.result(timeout=300)`, and the MCP server has to load the
768-dimension embedding model before it answers — which, while the Leadpipe indexer was
eating the machine, took longer than five minutes. Not a logic bug, a contention timeout
wearing a disguise. Fixes: raise the connect budget to 900 s, and print
`type(error).__name__` alongside the message so a silent exception can never happen again.

**Bug 2, found while fixing bug 1:** I was constructing a *fresh* `EspressoMenu` for every
single run, which meant spawning a new `codenib mcp` process and reloading the embedding
model for all eight tasks. Wasteful and a good way to re-trigger bug 1. Now the runner
caches one menu per arm and reconnects only when the repository changes, and `Barista` no
longer closes a menu it does not own.

I also moved `menu.open_for()` inside the `try`, because previously a failure during
connection skipped `close()` entirely and leaked the subprocess.

### 16. The first paired result, and it goes the wrong way

`sr-hmac`, `gemma-4-31b`, both arms, same model, same prompt, same turn cap:

| arm | input tokens | turns | found the file |
|-----|-------------:|------:|:--------------:|
| control (`grep` + `read_file`) | **3,531** | 3 | yes |
| treatment (`codenib mcp`) | **14,480** | 3 | yes |

**The treatment arm cost 4.1x MORE, not 50–87% less.** Both found the right file in the
same number of turns.

I logged per-invocation tokens precisely so I could explain a result like this instead of
just reporting it. The decomposition:

| turn | control | treatment | what happened |
|-----:|--------:|----------:|---------------|
| 1 | 307 | 1,182 | **identical** user prompt (676 chars both) |
| 2 | 1,503 | 4,518 | control's `grep` returned one line; `search_semantic` returned whole function bodies |
| 3 | 1,721 | 8,780 | control read 6 targeted lines; treatment added `search_bm25`, more whole bodies |

Two distinct, compounding costs:

**1. Tool-schema overhead — a fixed tax, paid every turn.** At turn 1 the user message is
byte-identical across arms, yet the treatment prompt is **875 tokens larger**. That is
purely the tool definitions: nine MCP tools with paragraph-long descriptions versus two
compact ones. Over a 3-turn run that is ~2,600 tokens of pure overhead before any code is
retrieved. On a 16-turn run it would be ~14,000. **Nothing in the paper's accounting
surfaces this**, because the paper's arms all share a tool set — schema cost cancels out
there and cannot cancel here. It is the single clearest consequence of changing the axis of
comparison.

**2. Retrieval returns more than you asked for.** `search_semantic` returns the top-k
matches *with full source inline*. That is genuinely better evidence — it is why the
treatment arm answers confidently — but every byte lands in history and is re-charged on
every later turn. The control agent's `grep` returned a single 60-character line, and it
then read exactly 6 lines. Surgical.

**My honest read:** on a 33-file repository, a competent `grep` is simply hard to beat.
The control agent guessed the right pattern (`timingSafeEqual`) on its first try and was
done. CodeNib is engineered for the case where that guess *fails* and the agent flails for
ten turns — which is where the paper's 25.9k–159.7k baselines come from. I am measuring a
regime the system was not designed for, and the tool-schema tax is a real cost that shows up
the moment you swap tool sets rather than swap prompts.

This is the number that disagrees with the paper, and it is more interesting than agreement
would have been. Full table below once all eight tasks are in.

### 17. SalesRabbit sweep complete — all three tasks, both arms

Every run re-executed at temperature 0 reproduced its earlier token count **exactly**
(3,531 and 14,480 on the re-run of `sr-hmac`). These are not noisy single samples.

| task | control tokens | control turns | codenib tokens | codenib turns | ratio |
|------|---------------:|--------------:|---------------:|--------------:|------:|
| `sr-hmac` | 3,531 | 3 | 14,480 | 3 | 410% |
| `sr-loop` | 3,736 | 3 | 15,388 | 3 | 412% |
| `sr-slot` | 3,561 | 3 | 5,107 | **2** | **143%** |

**Correctness: 3/3 for both arms.** Nobody lost accuracy. The treatment arm simply cost
more, with a median of **410% of control** — where the paper's selected arms land at
13–50% of grep/read.

`sr-slot` is the most informative row and it points at the real mechanism. There, the
treatment agent asked `search_semantic` once, got `calcRoundedDuration` back with its full
body, and answered immediately — **two turns instead of three.** Saving that one turn
collapsed the penalty from ~410% to 143%.

That is the whole story in one row: **the tool-schema tax is charged per turn, so CodeNib
only wins when its better retrieval actually removes turns.** On this repository it usually
does not, because `grep` with a well-chosen pattern already lands on the first try. The
paper's regime is the one where grep *fails* repeatedly — that is where 16-turn, 159k-token
baselines come from, and where amortizing a fixed per-turn overhead across saved turns
becomes a win.

Cost accounting from this sweep, for the record: 10,828 control tokens versus 34,975
treatment tokens across three tasks.

### 18. Indexing cost, measured (step 2 deliverable)

`SalesRabbit_automation`, 33 source files, 216 chunks (192 `L2` + 24 `L0`), on CPU:

| view | status | build time |
|------|--------|-----------:|
| `bm25` (lexical) | fresh | **0.45 s** |
| `vector` (dense) | fresh | **209.09 s** |
| `symbol_graph` (structural) | **failed** | 2.08 s |
| **total** | | **212.1 s** |

Disk, **2,813,627 bytes total (2.68 MB)**:

| artifact | size |
|----------|-----:|
| `bm25/` | 185.2 KB |
| `vector/` (incl. `l0/` 93.2 KB, `l2/` 750.1 KB) | 1,714.3 KB |
| `repo_manifest.json` | 4.9 KB |

That is roughly **85 KB of index per source file**, dominated by the dense view. The
lexical view is nearly free in both time and space — 0.45 s and 185 KB — which is worth
remembering given it is the only view you get from a default install.

### 19. Leadpipe fought back — three indexing attempts

`Leadpipe_CRM` is 249 source files against SalesRabbit's 33, and 1,412 `L2` chunks against
192. It exposed the CPU cost properly.

| attempt | batch | `max_seq_length` | outcome |
|---------|------:|-----------------:|---------|
| 1 | 4 | model default (8192) | **abandoned.** Working set 5.5 GB, free RAM fell to 0.74 GB, CPU advancing at ~12% of one core — pure swap-thrash. Zero of 353 `L2` batches completed. |
| 2 | 4 | 2048 | **abandoned.** No thrashing (0.95 GB working set, 4.65 GB free), so this was honest compute — but a steady ~3 batches/min with no acceleration meant ~100 more minutes. |
| 3 | 8 | **512** | in progress |

Attempt 2 is the interesting one, because it *falsified my earlier conclusion*. On
SalesRabbit I measured that sequence length barely mattered and batch size was everything.
That was true **for SalesRabbit**, whose chunks are small TypeScript functions that never
approach the cap. Leadpipe's Python chunks are much larger — files like
`vapi_agent_config.py` (1,854 lines) and `voice.py` (1,042 lines) produce chunks that hit
the 300-line chunk ceiling — so here the sequence cap dominates, exactly as I had originally
(wrongly, for the wrong repo) guessed.

**The honest lesson: both knobs matter, and which one dominates depends on the repository.**
A conclusion measured on one repo did not transfer to the other. Good reminder that "I
measured it" is only as strong as what you measured it on.

Attempt 3 drops the cap to 512 tokens and raises the batch to 8. Attention is quadratic in
sequence length, so 4 x 2048² -> 8 x 512² is roughly an 8x reduction in attention work per
batch at the same token throughput.

**The quality cost, stated plainly:** 512 tokens is roughly 50–60 lines of code. Chunks
longer than that are truncated for embedding purposes, so a very long function is
represented by its signature, docstring, and opening body. For retrieval that is usually the
most identifying part, but it is a real fidelity loss and it is a deviation from anything
the paper evaluated. I chose full-repository scope over full-chunk fidelity, because a
larger repository is the more informative setting for testing the paper's claim — the whole
point is that CodeNib should win when discovery is expensive.

**Attempt 3 worked.** `Leadpipe_CRM`, 249 source files, 1,412 `L2` + 216 `L0` chunks,
languages detected as python + javascript + typescript:

| view | status | build time |
|------|--------|-----------:|
| `bm25` | fresh | **0.95 s** |
| `vector` | fresh | **1,924.11 s (32.1 min)** |
| `symbol_graph` | **failed** | 0.19 s |
| **total** | | **1,926.8 s** |

**Disk: 21,330,919 bytes = 20.3 MB.**

Side-by-side, the two repositories:

| | SalesRabbit | Leadpipe |
|---|---:|---:|
| source files | 33 | 249 |
| chunks (`L2` + `L0`) | 216 | 1,628 |
| lexical build | 0.45 s | 0.95 s |
| dense build | 209 s | 1,924 s |
| index size | 2.68 MB | 20.3 MB |
| index bytes per source file | ~85 KB | ~86 KB |

Index size scales almost perfectly linearly with source files (~85 KB/file both times),
which is a tidy result. The dense build is ~99.95% of total build time in both cases; the
lexical view is essentially free.

The `symbol_graph` failed here too, in 0.19 s — Python needs `scip-python`, just as
TypeScript needed `scip-typescript`. **Neither language's structural view is obtainable
from a pip install.** That is consistent across both repositories and is the clearest
packaging gap I found: one of the paper's three headline views simply is not available to
someone who installs the published artifact.

### 20. Is Leadpipe's retrieval actually right? Yes — 5/5 at rank 1

I was genuinely uncertain whether truncating to 512 tokens would wreck retrieval quality,
so I tested it against all five ground-truth files before running any agent. Behavioral
queries, `search_semantic`, top-5:

| query | expected file | rank |
|-------|---------------|-----:|
| "normalize phone number to E164 format" | `backend/app/core/phone.py` | **1** |
| "fuzzy match misspelled city name" | `backend/app/services/city_matching.py` | **1** |
| "translate postgres constraint violation to readable message" | `backend/app/core/db_errors.py` | **1** |
| "send sms via twilio provider" | `backend/app/integrations/twilio_client.py` | **1** |
| "decide next action ask field or return complaint json" | `backend/app/ai/decision_engine.py` | **1** |

**Top-5 recall 5/5, and every single one at rank 1.** Not one query needed the file name or
the function name — these are pure behavioral descriptions across a 249-file repository, and
the dense view put the right file first every time. The neighbouring results are sensible
too (the corresponding test files, the route that calls the client).

I want to be fair to CodeNib here, because the token result is unflattering: **the retrieval
quality is genuinely excellent, and it survived a 4x truncation of the embedding window on
CPU-only hardware with no GPU.** Whatever the token accounting says, the dense view does the
job it claims to do.

### 21. Fairness disclosures before the final table

Things that could bias my numbers, stated up front rather than buried. Two of the three
favour the treatment arm.

**1. I cap MCP observations at 12,000 characters.** `search_semantic` returns full function
bodies, and on Leadpipe those can be long. My harness truncates any tool observation past
12k chars. **This makes the treatment arm look better than it actually is** — without the
cap its token counts would be higher still. The control arm has comparable caps (40 grep
hits, 400 lines per read), so both are bounded, but the treatment arm is the one actually
hitting its ceiling.

**2. The treatment arm is running with two of three views.** No `symbol_graph`, so
`dependency_subgraph` / `lsp_definition` / `lsp_references` / `lsp_route` are dead weight —
they occupy schema tokens on every single turn while being unable to return anything. Four
of nine tools are pure overhead. A complete CodeNib install would either use those tools
productively or, at minimum, get more value for the schema cost it is already paying. **This
is the clearest way my result is unfair to CodeNib**, and it is not a choice I made — the
graph cannot be built from the published package.

**3. Both arms see an identical file universe.** `repo_walk.py` mirrors CodeNib's own
`DEFAULT_IGNORED_DIRS`. Verified: the control agent sees exactly 33 files in SalesRabbit,
matching the chunker's own count. So the control arm gets no advantage from a smaller search
space, and no penalty from grepping vendored code.

**4. Temperature 0, and re-runs reproduced token counts exactly.** `sr-hmac` produced 3,531
control tokens and 14,480 treatment tokens on two independent runs. These are not noisy
single samples, though they are single trajectories per condition — the paper bootstraps
over 100 snapshots and I have 8 tasks, so my confidence intervals would be wide if I
computed them. I do not claim statistical significance; I claim a measured effect large
enough that sampling noise is not a plausible explanation for a 4x gap.

### 22. Leadpipe reverses the result completely

The moment the repository got bigger, the sign of the effect flipped. Same code, same model,
same harness, same tasks format — only the repository changed.

| task | control | turns | codenib | turns | ratio |
|------|--------:|------:|--------:|------:|------:|
| `lp-phone` | 8,337 | 4 | 5,525 | 2 | **66%** |
| `lp-city` | 7,777 | 4 | 6,623 | 2 | **85%** |
| `lp-dberror` | **47,276** | **16 (capped)** | **6,569** | **2** | **14%** |

Compare with SalesRabbit, where the same treatment cost 410–412%.

#### `lp-dberror` is the whole paper in one row

The control agent **failed**. It burned all 16 turns, emitted no `FILES:` line at all, and
stopped on `turn_cap`. Its trajectory:

```
turn  1: 304 tokens   grep
turn  2: 1,475        grep
turn  3: 1,508        grep
...    (14 greps, 2 reads, monotonically growing) ...
turn 16: 5,734        grep      -> turn cap, no answer
```

**47,276 input tokens spent to find nothing.** Every failed grep stayed in history and was
re-billed on every subsequent turn. This is verbatim the pathology the paper's introduction
describes: *"each issue repeats model-directed grep/read discovery and carries its
task-specific observations through later turns."* I did not construct this task to produce
this outcome — I wrote it from the source before running anything, and the agent simply
could not guess that "readable message for a constraint violation" lives in a file called
`db_errors.py` behind Postgres SQLSTATE codes like `23514`.

The treatment agent called `search_semantic` once and answered in two turns for **6,569
tokens**: **13.9% of control, an 86.1% saving, plus a correctness win.**

That 13.9% is worth sitting with. The paper's Gemma 4-12B figure is **12.9% of grep/read
tokens**, the strongest of its five models. I am running `gemma-4-31b` — same family, larger
— and independently measured **13.9%** on a task in the same regime. I did not expect to land
that close to a paper number, and I want to be explicit that it is a single task rather than
a distribution, so the precision is partly luck. But the *mechanism* reproduced exactly, and
that is the part that matters.

#### What actually determines the sign

Both repositories, same tool sets, same model. The difference is entirely **how many turns
the control arm needs**:

| repo | control turns | control tokens | codenib turns | ratio |
|------|--------------:|---------------:|--------------:|------:|
| SalesRabbit (33 files) | 3 | ~3.6k | 2–3 | 143–412% |
| Leadpipe (249 files) | 4 | ~8k | 2 | 66–85% |
| Leadpipe, hard task | 16 | 47k | 2 | **14%** |

The treatment arm is remarkably **flat** — every Leadpipe espresso run took exactly 2 turns
and 5.5k–6.6k tokens regardless of task difficulty. The control arm is the variable one,
ranging from 3,531 to 47,276 tokens. **CodeNib is not cheap; it is predictable.** It buys a
roughly constant cost in exchange for removing the tail risk of a discovery spiral.

That reframing is, I think, the actual finding, and it is more useful than either "87%
savings" or "4x more expensive." Which of those two numbers you get depends entirely on
whether your agent's grep would have gotten lucky.

### 23. `lp-sms` breaks my generalization, and I am glad it did

I wrote the "CodeNib is flat and predictable" paragraph above after three Leadpipe tasks.
The fourth demolished it:

| task | control | turns | codenib | turns | ratio |
|------|--------:|------:|--------:|------:|------:|
| `lp-sms` | 16,012 | 6 | **37,795** | 5 | **236%** |

The treatment arm used **fewer turns** and still cost **2.4x more**. So much for flat.

The trajectory explains it:

```
turn 1:  1,179 tokens   search_semantic
turn 2:  4,980          search_bm25
turn 3:  9,137          search_regex
turn 4:  9,203          search_bm25
turn 5: 13,296          (answer)
```

**Four searches across four different tools.** The agent went semantic, then keyword, then
regex, then keyword again — each returning full function bodies that stacked up in history.

This is a mechanism I had not anticipated and it is worth naming: **a broad tool surface
induces exploration.** Nine tools present nine plausible next actions, and a model that is
not yet confident will try several. The control agent has exactly two tools; its action
space is narrow, so it converges or dies. Adding capable tools does not merely change the
cost per call, it changes the *policy* the model follows.

The paper cannot observe this effect at all, because its arms share a tool set. It is
specific to the tool-substitution experiment I was asked to run — and I think it is the most
genuinely novel thing I found, precisely because it falls outside the paper's design.

### 24. Final results — all 8 tasks, both arms

| task | repo | control tokens | control found | codenib tokens | codenib found | ratio |
|------|------|---------------:|:-------------:|---------------:|:-------------:|------:|
| `lp-dberror` | Leadpipe | 47,276 | **no** | 6,569 | yes | **14%** |
| `lp-phone` | Leadpipe | 8,337 | yes | 5,525 | yes | 66% |
| `lp-decision` | Leadpipe | 7,923 | yes | 6,172 | yes | 78% |
| `lp-city` | Leadpipe | 7,777 | yes | 6,623 | yes | 85% |
| `sr-slot` | SalesRabbit | 3,561 | yes | 5,107 | yes | 143% |
| `lp-sms` | Leadpipe | 16,012 | yes | 37,795 | yes | 236% |
| `sr-hmac` | SalesRabbit | 3,531 | yes | 14,480 | yes | 410% |
| `sr-loop` | SalesRabbit | 3,736 | yes | 15,388 | yes | 412% |

| arm | runs | total input tokens | mean/task | mean turns | found |
|-----|-----:|-------------------:|----------:|-----------:|------:|
| control (`grep` + `read_file`) | 8 | **98,153** | 12,269 | 5.4 | **7/8** |
| treatment (`codenib mcp`) | 8 | **97,659** | 12,207 | **2.6** | **8/8** |

**Median paired ratio: 114% of control.** The paper's selected arms sit at 13–50%.

#### Reading these numbers honestly

**The aggregate is a near-perfect tie — 97,659 vs 98,153, a 0.5% difference — and that tie
is a coincidence, not a finding.** It is the sum of large effects in opposite directions:
CodeNib saves ~40k tokens on one task and loses ~11k, ~12k, and ~22k on three others. Anyone
quoting "CodeNib is token-neutral" from this table would be reporting an artifact of which
eight tasks I happened to pick. I am stating the total because hiding it would be worse, not
because it means anything.

**The median of 114% is the more defensible summary**, and it does not reproduce the paper's
50–87% savings. On my tasks, with only the tool set changed, CodeNib is roughly
token-neutral-to-slightly-worse at the median.

**The two columns that do hold up:**

- **Correctness: 8/8 versus 7/8.** The treatment arm never failed. The control arm burned
  47k tokens and 16 turns on `lp-dberror` and produced no answer at all.
- **Turns: 2.6 versus 5.4.** The treatment arm reached an answer in roughly half the model
  invocations, every time. Under the free tier's 5-requests-per-minute limit that is a
  wall-clock halving, which matters more in practice than the token count does.

#### Why I do not think this refutes the paper

Three reasons, in order of importance:

1. **I ran a different experiment, and I knew that going in** (see `PAPER_ARMS.md`). The
   paper never changes tool sets; it changes prompt history with tools held fixed. Swapping
   tools introduces a per-turn schema tax (~875 tokens measured) that the paper's design
   cancels out by construction. My number and its number are not commensurable, and the gap
   between them is largely explained by that one term.
2. **My treatment arm is running crippled.** No `symbol_graph`, so four of nine tools are
   schema overhead that can never return anything. I am paying the full breadth cost of
   CodeNib's tool surface while receiving two-thirds of its capability, because the published
   package cannot build the structural view without external SCIP binaries.
3. **Where the regimes overlap, the paper reproduces precisely.** `lp-dberror` is the one
   task in my set that lands in the paper's baseline regime (47k control tokens, 16 turns,
   failure). There CodeNib used **13.9% of control tokens** — against the paper's 12.9% for
   the same model family. That is the paper's claim, confirmed, on the tasks the paper is
   about.

#### What I would actually tell someone deciding whether to adopt this

Not "87% savings" and not "4x worse." The measured answer is conditional:

- If your agent's `grep` usually succeeds in two or three turns — small repo, conventional
  naming — **CodeNib will cost you more tokens.** Measured: 143–412% on a 33-file repo.
- If your agent regularly spirals — large repo, behavioral questions, domain vocabulary that
  does not appear in identifiers — **CodeNib pays for itself many times over and converts
  failures into successes.** Measured: 14% of control on exactly such a task.
- **The variance reduction is the real product.** Control tokens ranged 3,531 → 47,276
  (13.4x). Treatment ranged 5,107 → 37,795, and excluding the `lp-sms` exploration blowup,
  5,107 → 6,623 (1.3x). You are buying a tighter tail, not a lower mean.
- **Fewer tools would probably make CodeNib cheaper.** Nine tools cost ~875 tokens/turn in
  schemas and demonstrably invite redundant searching. A three-tool profile
  (`search_semantic`, `search_bm25`, `get_manifest`) would cut the fixed tax and narrow the
  action space. That is a concrete, testable follow-up.

### 25. What I would do next

Ordered by what I think would actually change the conclusion:

1. **Add the paper's `eager` arm.** Same two tools as control, but with the frozen top-10
   `L2` blocks pre-injected. This isolates candidate delivery from tool-schema cost and is
   the only way to compare against 50–87% honestly. It is maybe an hour of work now that the
   harness exists.
2. **Trim the tool surface** to three tools and re-run. I predict most of the SalesRabbit
   penalty disappears and `lp-sms` stops thrashing.
3. **Get a structural view.** Install `scip-python` / `scip-typescript` and give the four
   dead tools something to do.
4. **More tasks, and error bars.** Eight tasks with single trajectories is enough to show a
   large effect and not enough to estimate one. The paper bootstraps over 100 snapshots.
5. **Then, and only then, Q4** — the incremental-update speedups, which need the independent
   rebuild baseline that was explicitly out of scope here.

### 26. Closing thoughts on the experience

The paper is unusually honest, and reading it carefully was the highest-leverage hour of
this whole exercise. It repeatedly states what its measurements do *not* show, excludes
non-matching transitions from its speedups instead of averaging them in, and buries a real
negative result (compaction hurts Haiku) in plain sight rather than omitting it. That
honesty is why I trust the numbers I could not reproduce.

The artifact is a different story from the paper. `codenib doctor` is genuinely excellent
and caught a misconfiguration before it could waste my time. The dense retrieval is
outstanding — 5/5 at rank 1 on behavioral queries over 249 files, after I truncated the
embedding window 4x on CPU. But the default `pip install` ships one of three views; the
structural view cannot be built at all without external binaries; and the single parameter
that separates a 212-second index from one that never finishes is not reachable from the
CLI. The gap between "the system described in Section 8" and "the thing on PyPI" is the
main replication cost, and it is worth knowing before you budget an afternoon for this.

The biggest methodological lesson, though, was mine: I measured batch size versus sequence
length on SalesRabbit, concluded batch size was everything, and was then flatly contradicted
by Leadpipe. Same tool, same machine, opposite conclusion — because the chunk-size
distribution differed. "I measured it" is only as strong as what you measured it on. I would
have shipped the wrong recommendation with total confidence if the second repository had not
existed.

---

## Session 2 — the paper's actual arms

Section 25 said the biggest remaining gap was that I had never run the paper's own
`eager` and `eager+compact` policies, so I could not compare against 50–87% on equal terms.
This session closes that gap.

### 27. Implementing `eager` and `compact` faithfully

The critical discipline, straight from §7.4: **these arms use the control's tools** —
`grep` and `read_file`, nothing else. No MCP tools, no schema tax. Only the prompt history
differs. CodeNib appears here purely as the *offline* source of the candidate blocks.

**Freezing `C₁₀`.** The paper requires the candidates be frozen and identical across eager
and compact. `candidate_tray.py` connects to `codenib mcp` **once**, calls
`search_semantic(query=issue, top_k=10, level="l2")` per task, and writes `candidates.json`.
Nothing is retrieved during a run. The MCP tool signature turned out to already default to
`top_k=10, level="l2"` — literally the paper's `C_10` of `L2` blocks, which was a pleasant
surprise.

**A parsing bug worth recording.** My first pass split the concatenated tool output by
counting braces, and produced 10, 8, **0**, 10, 4, 5, 8 blocks across the eight tasks. The
brace counter was tripping over `{` and `}` *inside the code content itself*. The fix was to
stop reassembling text I had already destroyed: MCP returns one content block per result, so
I added `serve_blocks()` to `EspressoMenu` and parse each block as its own JSON document.
All eight tasks then returned exactly 10. **If I had not printed the per-task counts I would
have silently run `lp-dberror` with zero candidates and reported eager as a failure.**

**The compaction transition (Eq. 4).** After the tool batch at invocation `j` first contains
a *successful* read, history is replaced with `[system, question ‖ direction_seed]` where the
seed is exactly the paper's three parts: deduplicated read paths, the latest successful read
**in full**, and the first **600 characters** of the latest nonempty assistant message. It
fires once, is deterministic, and invokes no summarizer. `Receipt.compacted_at_turn` records
when it fired so the behaviour is auditable rather than assumed.

Two implementation details I checked rather than trusted:

- **`compacted_at_turn` is 0 for every eager run and non-zero for compact runs that read a
  file.** Verified in the receipts.
- **On `lp-decision`, eager and compact produced byte-identical results (4,986 tokens, 1
  turn, 0 tool calls).** That is correct, not a bug: the agent answered directly from `C₁₀`
  without calling any tool, so no read ever succeeded and the rewrite never fired. Compact
  degenerates to eager exactly as Eq. 4 specifies.

**Diagnostic before running anything:** does `C₁₀` even contain the answer?

| task | target rank in `C₁₀` | rendered `C₁₀` size |
|------|---------------------:|--------------------:|
| `lp-phone` | 1 | ~1,619 tokens |
| `lp-city` | 2 | ~2,241 |
| `lp-dberror` | 1 | ~2,576 |
| `lp-sms` | **absent** | ~1,662 |
| `lp-decision` | 1 | ~4,245 |
| `sr-hmac` | 1 | ~1,508 |
| `sr-loop` | 1 | ~3,578 |
| `sr-slot` | 1 | ~1,848 |

**7/8.** Note `lp-sms` — my earlier keyword probe ("send sms via twilio provider") put the
target at rank 1, but the full behavioral *question* does not retrieve it at all. Long
natural-language questions make worse embedding queries than distilled ones. That is a real
retrieval caveat and it is invisible unless you check.

Also note the cost this implies: `C₁₀` is 1.5k–4.2k tokens **re-charged on every turn**,
because eager never discards it.

### 28. Results — four arms, 8 tasks, 32 runs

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

Aggregates:

| arm | total tokens | aggregate | median | mean turns | found |
|-----|-------------:|----------:|-------:|-----------:|------:|
| control (`grep`+`read_file`) | 98,153 | 100% | 100% | 5.4 | 7/8 |
| codenib mcp (tool swap) | 97,659 | 99.5% | 114.3% | 2.6 | 8/8 |
| eager | 70,366 | 71.7% | 114.4% | 2.4 | 8/8 |
| **eager + compact** | **42,172** | **43.0%** | **70.8%** | 2.6 | **8/8** |

**The paper's arms work, and compact is the clear winner: 43% of control tokens in
aggregate — a 57% saving — at no cost in correctness.** Applying the paper's own selection
rule (among arms meeting the quality margin, fewest tokens wins), **compact is selected**,
exactly as the paper selects Compact for Gemma.

### 29. Split by repository — this is the real story

| | control | codenib | eager | **compact** |
|---|---:|---:|---:|---:|
| **Leadpipe (249 files), 5 tasks** | 87,325 | 71.8% | 44.1% | **32.3%** |
| **SalesRabbit (33 files), 3 tasks** | 10,828 | 323.0% | 294.4% | **129.3%** |

**On Leadpipe, compact uses 32.3% of grep/read tokens — a 67.7% saving — which is squarely
inside the paper's 50–87% band.** Eager at 44.1% (55.9% saving) is inside it too. Median
compact on Leadpipe is 47.8%, i.e. a 52.2% saving, again inside the band.

**On SalesRabbit every arm loses.** Compact is 129%, eager 294%, tool-swap 323%.

This is the single most useful thing I learned all session, and it partly **exonerates my
earlier result**. When my tool-swap arm cost 4x on SalesRabbit, the obvious explanation was
my ~875-token tool-schema tax. But the paper's own arms — which carry **no** schema tax, since
they use the control's two tools — *also* lose badly there, eager worst of all at 294%.

**So the dominant variable is not the tool schema and not the delivery policy. It is whether
the control agent's grep was going to succeed anyway.** On a 33-file repository it always
did, in three turns, for ~3.6k tokens. Any mechanism that front-loads context is paying for
insurance against a spiral that never happens.

### 30. Isolating retention, the way the paper does

Eager and compact receive byte-identical candidates, so their direct contrast isolates the
one-time history rewrite:

| scope | compact / eager |
|-------|----------------:|
| all 8 tasks | **59.9%** |
| Leadpipe | 73.2% |
| SalesRabbit | **43.9%** |

Compaction cuts token usage by ~40% overall and helps *most* where eager hurts most.
`sr-loop` is the extreme: eager spent **20,912** tokens over 4 turns re-sending a 3,578-token
`C₁₀`; compact spent **5,221** over 2 turns — **25% of eager**. The rewrite throws away both
the exploration transcript and the injected candidates once a read succeeds, and on this
model that is almost pure profit.

The paper reports Compact/Eager at **27.9% for Gemma 4-12B**. I measure **59.9%** on
`gemma-4-31b` across a different task set. Same direction, same conclusion (compaction is
worth it for the Gemma family), roughly half the magnitude. Given eight tasks against their
hundred snapshots, agreement on sign and selection is the most I would claim.

Worth remembering the paper's own warning here: **compaction is not universally good.** For
Claude Haiku 4.5 it *increased* tokens to 123.3% of eager, which is why Haiku's selected arm
is plain eager. My result is a Gemma result, not a general one.

### 31. Revised conclusion

My session-1 headline — "the tool swap costs 4x, the paper does not reproduce" — was
correct about what it measured and **wrong as a summary of CodeNib**. Now that all four arms
exist on the same tasks:

1. **The paper's mechanism reproduces.** On the repository where discovery is expensive,
   compact hits **32.3% of grep/read** — inside the claimed 50–87% band — with 5/5 correctness
   against the control's 4/5.
2. **Tool substitution is the weaker way to use CodeNib.** Tool-swap: 99.5% of control.
   Compact: 43.0%. Same retrieval engine underneath; **the difference is entirely how the
   evidence reaches the model.** Injecting ranked blocks into the prompt and then compacting
   beats handing the model search tools and letting it explore — a genuinely useful finding,
   and one I could only see by running both.
3. **Repository scale gates everything.** Every arm loses on 33 files; every arm wins on 249.
   Neither number generalizes without stating which regime you are in.
4. **The 875-token schema tax is real but secondary.** It explains part of the tool-swap
   penalty, not the SalesRabbit penalty, since the paper's schema-free arms lose there too.

If I had stopped after session 1 I would have published "CodeNib costs 4x more" with
measurements to back it up, and it would have been a materially misleading result. The
correct claim is narrower and more interesting: *the delivery policy matters more than the
tools, and both matter far less than whether grep was going to work anyway.*

---

## Session 3 — 2026-08-05 — auditing my own harness

No new runs. This session pointed the same scepticism I applied to the paper at my own
repository: re-derive every published number from the receipts, then hunt for the places
where the *writeup* is doing work the *data* does not support. Rule 1 of this log says
measure, never estimate. Rule 2 says a contradicting result is the interesting one. Neither
rule says the thing being audited cannot be me.

### 32. Re-deriving every published number from the receipts

I recomputed the results tables from `results_*/receipts.json` with a script that shares no
code with `tasting_notes.py`, so a bug in the aggregator could not hide itself.

| claim | published | recomputed |
|---|---|---|
| compact aggregate | 43.0% | 43.0% (42,172 / 98,153) |
| compact median | 70.8% | 70.8% |
| eager aggregate | 71.7% | 71.7% |
| tool-swap aggregate | 99.5% | 99.5% |
| Leadpipe compact | 32.3% | 32.3% |
| SalesRabbit compact | 129.3% | 129.3% |
| compact / eager | 59.9% | 59.93% |
| found | 7/8 → 8/8, Leadpipe 4/5 → 5/5 | confirmed |

All 32 runs are present with per-turn `prompt_tokens` and full transcripts. Nothing is
estimated and nothing is unbacked.

One number came out better than I had any right to expect. The ~875-token schema tax was
reported as an approximation; the first-turn delta between the two arms is **exactly 875
tokens on all eight tasks**, because the tool schemas are fixed and the system prompt is
shared. It should have been reported as an exact constant, not a "~".

### 33. A truncation I disclosed for one arm and not for the other

`RESULTS.md` explicitly flags the 12,000-character cap on MCP observations and calls it
"a caveat that flatters the treatment arm". Good. But `candidate_tray.py` has
`MAX_BLOCK_CHARACTERS = 2000`, and I never wrote that down anywhere.

It bites more than I assumed:

| task | blocks at the 2,000-char cap |
|------|-----------------------------:|
| `sr-loop` | **5 / 10** |
| `lp-decision` | 3 / 10 |
| `lp-city` | 2 / 10 |
| the other five | 1 / 10 each |

This shrinks `C₁₀`, which lowers the token counts of **eager and compact** — the two arms
that produce my headline. Same class of caveat as the 12k cap, disclosed for the arm it hurt
and silent for the arms it helped. That is exactly the asymmetry I would have called out in
someone else's paper, and the direction of the omission is not flattering: I disclosed the
caveat that made my negative result look worse and forgot the one that made my positive
result look better.

It does not change the sign of anything — `sr-loop` compact is 139.7% of control with five
blocks truncated, so an uncapped `C₁₀` would make eager look *worse*, not compact better —
but "it happens to point the safe way" is not a substitute for saying it.

### 34. Compaction bought its tokens by spending turns

I reported mean turns 2.4 (eager) → 2.6 (compact) and left it there. The per-task numbers say
something more specific:

| task | eager turns | compact turns |
|------|------------:|--------------:|
| `lp-dberror` | 2 | **3** |
| `lp-sms` | 3 | **4** |
| `sr-hmac` | 2 | **3** |
| `sr-slot` | 2 | **3** |
| `sr-loop` | 4 | **2** |
| `lp-phone`, `lp-city`, `lp-decision` | unchanged | unchanged |

**Compaction increased turn count in 4 of 8 tasks and reduced it in one.** The mechanism is
obvious in hindsight: the rewrite discards `C₁₀`, so when the first read was not the right
file, the agent has to go looking again. `lp-dberror` and `sr-slot` both spend a fresh `grep`
after the rewrite that eager never needed.

This matters because elsewhere in the writeup I argue that halving model invocations halves
wall-clock time under a rate-limited endpoint, and treat the turn reduction as a real part of
the product. If turns are a benefit when the tool-swap arm delivers them, they are a cost when
compaction takes them away. Compact is still the right selection on tokens — but it is buying
those tokens with round trips, and I did not say so.

### 35. Two latent bugs in the harness that never fired

Neither affected a single published number. Both were waiting.

**`matches_expected` was a bidirectional substring test.** `left.endswith(right) or
right.endswith(left)`, unanchored — so `policy.py` matched an expected `y.py`. Every one of
the 32 runs cited exact repo-relative paths, so the correctness column is sound, but the
metric would silently inflate on a repository with less tidy filenames. Now anchored at a path
separator: a bare basename still counts, an accidental substring does not. Re-scoring all 32
runs through the new matcher produces **0 flips**.

**`PourRate.wait_for_room` could raise `ValueError` mid-run.** With an empty history and a
request larger than the whole per-minute token budget, the early-return guard fails and
`min()` is called on an empty sequence. `lp-dberror` control was building 14k-token prompts; a
cold rate window plus a 30k-token prompt would have killed the run at the worst possible
moment, on the one task that produces the paper's headline regime. Now it returns and lets the
endpoint decide.

### 36. The reproduce commands had rotted, and one failed silently

Worse than a wrong number, because it is the part a reader actually executes.

`tasting_notes.py results_*\receipts.json` — the aggregation step in `REPRODUCE.md` — **writes
an empty table and exits 0** under PowerShell. PowerShell does not glob-expand arguments to
native executables, so the pattern arrives as a literal string, `is_file()` returns False, and
`collect()` had a bare `continue`. I verified this by running it. Anyone following the doc end
to end gets an empty `RESULTS_ALL_ARMS.md` and no indication that anything went wrong. This is
the worst defect found this session: a reproduction guide whose final step fails quietly is
worse than one that fails loudly.

`RESULTS.md`'s two "Reproducing" blocks had drifted from `REPRODUCE.md`, which stayed correct:

- `cafe.py --menus filter,espresso` — hard fail. The arm names were renamed to
  `control`/`codenib` and this copy was never updated.
- `tasting_notes.py ... --out RESULTS.md` — would overwrite this hand-written analysis with a
  19-line generated table.
- One `bean_mill.py --batch-size 8` line standing in for two different per-repo commands,
  twelve lines above prose quoting the 212 s SalesRabbit figure that came from
  `--batch-size 4`. §12 is the whole story of why that distinction matters, and I collapsed it
  anyway.

### 37. What changed, and what did not

Fixed, in three files:

| file | change |
|---|---|
| `tasting_notes.py` | expands globs itself; missing receipts file and no-match glob both exit 1; refuses to render an empty table |
| `brew_kit.py` | `matches_expected` anchored at a path separator; `PourRate` empty-history guard |
| `RESULTS.md` | both reproduce blocks corrected against `REPRODUCE.md`; per-repo batch sizes restored; no longer aims `--out` at itself |

**No receipts, transcripts, or reported numbers were touched.** Regenerating
`RESULTS_ALL_ARMS.md` from the committed receipts with the fixed aggregator reproduces the
committed file exactly, which is the check that the aggregator changes were inert.

Still outstanding, all of them prose rather than code:

1. The 2,000-char candidate cap needs disclosing in `RESULTS.md` next to the 12k cap.
2. `RESULTS.md` should say compaction never fired on `lp-decision`, so compact/eager 59.9% is
   effectively over seven tasks. (§27 records this; the results doc does not.)
3. `RESULTS.md` should note that eager and compact answered `lp-decision` with zero tool
   calls, straight out of `C₁₀` — that run's "found" measures retrieval, not agent behaviour,
   and it violates the system prompt's "do not emit FILES until you have inspected the code".
4. The turn-count finding in §34.

Two claims I could not verify and should soften rather than repair:

- **"Both arms see an identical file universe."** The grep/read universe is an 11-suffix
  allowlist in `repo_walk.py`; CodeNib's indexer has its own inclusion rules and I never
  compared the two sets. There is also a small asymmetry inside the control arm: `read_file`
  will open any file, `grep` only searches the allowlist.
- **"Re-runs reproduced token counts exactly."** True, and I stand by it, but it rests on one
  task — `sr-hmac`, both arms (§17). The plural implies more repetition than I did, and no
  repeat data is committed. One repeat across 32 cells is not "these are not noisy single
  samples"; it is one non-noisy pair.

### 38. What I take from auditing my own work

The numbers held up completely, which was the outcome I expected and the least interesting
part. Everything worth recording was in the gap between the receipts and the prose: a
truncation constant disclosed for the arm it hurt and not the arm it helped, a turn-count cost
I reported as a mean and never read, and a reproduction step that fails without saying so.

None of those are dishonesty and none of them move a result. They are all the same failure
mode — **the writeup drifting from the data in the direction of the story I wanted to tell** —
and I only found them by recomputing from raw receipts rather than re-reading my own tables.
Which is the same lesson as §12, where I trusted a conclusion measured on a single repository:
the check has to come from outside the thing being checked.

Keeping the receipts and full transcripts in the repo is what made this session possible at
all. If I had committed only the summary tables, every one of these would have been
undiscoverable, including by me.

### 39. Closing the four disclosures

§37 left four items outstanding on the grounds that they were prose rather than code. Prose
is where every problem this session actually lived, so leaving them open would have been the
wrong place to stop. All four are now in `RESULTS.md`.

**1. The 2,000-char candidate cap**, added directly under the `C₁₀` definition in Part 2 —
deliberately *before* the results table rather than in a caveats section at the end, and
phrased as "a caveat that flatters *these* arms, stated in the same breath as the one that
flatters the tool-swap arm", so the asymmetry §33 identified is visible rather than merely
corrected. It includes the per-task binding counts and states the expected direction: an
uncapped `C₁₀` is re-charged every turn by eager and discarded once by compact, so lifting
the cap should *widen* compact's margin, not close it. That is a prediction, not a
measurement, and it is labelled as one.

**2 and 3. `lp-decision`**, added to "Retention, isolated" where the 59.9% ratio is claimed.
The compact/eager contrast is over seven effective tasks: on `lp-decision` the rewrite never
fired, the arms produced byte-identical receipts, and the 62.9% appears twice in the per-task
table as an identical pair rather than an independent observation. §27 had recorded this;
the results document had not, and the results document is what a reader quotes.

The second half is the part I nearly left out. Both arms cited `decision_engine.py` with zero
tool calls, so `found` on that task measures retrieval, not agent behaviour — and it means
the system prompt's "do not emit FILES until you have actually inspected the code" was
violated on 2 of 32 runs. Injected context makes that failure mode reachable in a way the
grep/read control structurally cannot reproduce, which is a mild point *against* candidate
injection sitting inside the section arguing for it. That is the right place for it.

**4. The turn-count cost**, added immediately after the "compact wins" claim rather than
somewhere safely downstream of it. The per-task table shows compaction raising turns on 4 of
8 tasks and lowering it on one, with the mechanism (discarding `C₁₀` forces a re-search when
the first read misses) and the explicit concession that this cuts against the wall-clock
argument I made for the tool-swap arm in Part 1. Compact remains the selected arm on tokens.
It is not free on latency, and the writeup now says so where the win is claimed.

**What did not change:** no receipt, no transcript, no measured number. Every addition is
either a fact already sitting in the committed data or a labelled prediction.

Two items from §37 remain deliberately open, because they need measurement rather than
wording: verifying that CodeNib's indexer and `repo_walk.py`'s 11-suffix allowlist really do
see the same file universe, and repeating more than one task before the plural in "re-runs
reproduced token counts exactly" is earned.

The pattern across §33–§34 and this section is worth naming once more, because it is the
transferable lesson: **none of these were wrong numbers.** They were true statements placed
where they did the least damage to the story — a cap disclosed for the arm it hurt, a cost
reported as a mean, a degenerate run recorded in the build log but not the results. Auditing
for wrong numbers would have found nothing. The numbers were never the problem.
