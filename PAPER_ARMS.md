# What the CodeNib paper's "arms" actually are

Written because my experiment deliberately does something different, and the difference is
easy to miss. If you read only the abstract you will come away with the wrong idea of
where the 50–87% saving comes from.

Source: *CodeNib: A Multi-View Data System for Serving Repository Context to Coding
Agents*, Yu et al. (arXiv:2607.25431v1). The relevant parts are §4.2 "Context delivery",
§7.4 "Context Policies", Figure 4, and §9.7 "Q5".

---

## The one-sentence version

**The paper's three arms all use the same tools. They differ only in what is already
sitting in the prompt.** My experiment is the opposite: same prompt strategy, different
tools. These measure different things, and a number from one does not refute the other.

---

## What an "arm" is

An arm is one experimental condition in Q5, the agent-context experiment. Every arm holds
all of the following **fixed**:

- the issue text (the task given to the agent)
- **the tool set**
- the token budget
- the turn cap (16 turns)
- the model and its parameters (temperature 0)
- the repository commit
- the answer format

Exactly one thing varies: **the prompt history**. That is the whole experiment. The
authors are measuring context *delivery*, not context *retrieval* — retrieval is frozen
before the arms even start.

Notation used below, straight from §7.4:

| Symbol | Meaning |
|--------|---------|
| `S` | system prompt |
| `Q` | the clean issue text |
| `C₁₀` | the **frozen top-10 embedding-ranked L2 code blocks** |
| `e₁:ⱼ` | the exploration transcript up to invocation `j` |
| `D` | the "direction seed" (defined below) |

`C₁₀` deserves emphasis. It is *frozen* — computed once, before the run, with
Qwen3-Embedding-0.6B, and identical for every arm that receives it. It is **L2** units,
meaning callable definitions (functions/methods), not whole files. Q5 fixes k=10.

---

## The three arms

### Arm 1 — `grep/read` (the baseline)

History starts as `[S, Q]`.

The agent gets the issue and nothing else. It must discover the relevant code itself by
calling tools, turn after turn, accumulating every observation in its history. Every
tool result it has ever seen is re-sent on every subsequent model invocation.

This is the arm everything else is normalized against. Its absolute cost varies wildly by
model — **25.9k to 159.7k tokens per query** — which is exactly why the paper reports
percentages rather than raw token counts.

### Arm 2 — `eager`

History starts as `[S, Q, C₁₀]`.

Identical to arm 1 in every respect **except** that the ten ranked `L2` blocks are already
in the prompt before the agent takes its first action. The agent still has the same tools
and can still grep and read as much as it likes.

The mechanism being tested: **candidate injection**. Does handing the agent pre-ranked
code up front stop it from burning turns on discovery?

Note there is no truncation here. Eager keeps its prefix for the whole run.

### Arm 3 — `eager + compact`

History starts as `[S, Q, C₁₀]` — the *same* `C₁₀` as arm 2 — and then rewrites itself
**once**.

The rewrite fires at a precisely defined moment: let `j` be the model invocation whose
completed tool batch **first contains a successful read**. After that batch produces `Hⱼ`,
the history is replaced (Eq. 4):

```
Hⱼ = [S, Q ‖ C₁₀, e₁:ⱼ]   ──►   Ĥⱼ = [S, Q ‖ Dⱼ]
```

Everything in `e₁:ⱼ` — the entire exploration transcript, and the injected candidates
themselves — is **discarded**. What survives, in `Dⱼ`, is exactly three things:

1. deduplicated read paths,
2. the latest successful read result, **in full**,
3. a bounded prefix of the latest nonempty assistant message — **the first 600
   characters**, as a "direction cue".

Invocation `j+1` consumes `Ĥⱼ`; later invocations append normally on top of it.

Three properties worth stating clearly, because they are what make this a *systems*
contribution rather than a prompting trick:

- **It is deterministic.** No summarization model is invoked. Nothing is paraphrased. It
  is a mechanical splice.
- **It changes retention, not retrieval.** Same candidates, same tools, same ranking.
- **It creates exactly one new cache prefix.** Every invocation after the rewrite extends
  a fixed prefix and can reuse its KV cache. (The paper is careful to say cache hits and
  prefill latency were *not* measured — the token axis is provider-reported prompt +
  completion tokens, not cache-adjusted cost.)

Since arms 2 and 3 receive identical candidates, **their direct contrast is the only clean
isolation of retention** as a mechanism. Any comparison against arm 1 confounds retention
with candidate delivery.

---

## Where 50–87% actually comes from

The abstract says "50–87% fewer trajectory tokens than paired grep/read". That is not one
number and it is not one mechanism. It is the per-model best arm, and the selection
differs by model:

| Model | Selected arm | Tokens vs grep/read | Saving |
|-------|-------------|--------------------:|-------:|
| Claude Haiku 4.5 | **Eager** | 49.9% | 50.1% |
| Qwen3.5-9B | Compact | 45.1% | 54.9% |
| Qwen3.5-27B | Compact | 44.8% | 55.2% |
| **Gemma 4-12B** | Compact | **12.9%** | **87.1%** |
| Gemini 2.5 Flash | Compact | 35.8% | 64.2% |

So "87%" is one model — Gemma 4-12B — and "50%" is Claude Haiku 4.5. The range is a range
*across models*, not a confidence interval.

The selection rule (§4.3) is: among arms whose paired 95% interval on ΔAnswerRecall@5
versus grep/read has a **lower bound ≥ −0.05**, pick the one with fewest tokens. The
authors explicitly call this "a reporting threshold, not a pre-registered equivalence
test", which I appreciate.

### The finding the abstract hides

**Compaction is not uniformly dominant.** Compact/Eager token usage ranges from **123.3%
for Haiku** — compaction made Haiku *more* expensive than plain eager — down to 27.9% for
Gemma. That is why Haiku's selected arm is Eager.

That is a genuinely interesting negative result and it is buried in §9.7. If you were
going to adopt one of these policies, the honest advice is "measure it on your model",
not "compact everything".

---

## Status: both experiments have now been run

This document was written **before** any measurement, to record the distinction between the
paper's design and the tool-swap experiment I was asked to run. That distinction still
stands and the section below is unchanged.

**Update:** the paper's arms were subsequently implemented and run too. There are now four
arms across the same 8 tasks (32 runs). Results are in
`CodeNib-Replication/RESULTS.md`; the short version:

| arm | what varies | aggregate tokens vs control |
|-----|-------------|----------------------------:|
| control `grep/read` | — | 100% |
| **codenib mcp** (tool swap) | tool set | 99.5% |
| **eager** (paper) | prompt history | 71.7% |
| **eager + compact** (paper) | prompt history | **43.0%** |

The caution written below — "if my saving comes out well below 50%, the first hypothesis is
that these are different experiments, not that the paper is wrong" — turned out to be
exactly right. The tool swap lands at 99.5% of control while the paper's compact arm lands
at 43.0% on the *same tasks with the same retrieval engine*. On the larger repository alone,
compact reaches **32.3%** — inside the paper's claimed 50–87% band.

**The delivery policy matters more than the tool set.** That is the headline, and it is only
visible because both experiments were run.

---

## How the tool-swap experiment differs from the paper's, and why that is fine

My replication holds the *prompt strategy* fixed and varies the **tool set**:

| | Paper's Q5 | My replication |
|---|---|---|
| What varies | prompt history | **tool set** |
| What is fixed | tool set, budget, model, turn cap | prompt strategy, budget, model, turn cap |
| Control | `grep/read` with `[S, Q]` | `grep` + `read_file` |
| Treatment | `eager` / `compact` | **`codenib mcp` tools** |
| Mechanism tested | candidate injection, retention | **retrieval quality via better tools** |

This was a deliberate choice (and a deliberate answer to a question I raised before
starting). It is a legitimate and arguably more practically relevant question — "if I swap
my agent's grep for CodeNib's MCP server, what happens?" is what an engineer actually wants
to know. But it is **not** the paper's experiment, so:

- If my saving comes out well below 50%, the first hypothesis is **"these are different
  experiments"**, not "the paper is wrong."
- My treatment agent gets no pre-injected `C₁₀` and does no history rewriting. It has to
  *call* a semantic search tool and pay for the result as a tool observation, where the
  paper's eager arm gets equivalent content for free in the opening prompt.
- Conversely, my treatment agent can issue *targeted* semantic queries mid-run, which the
  paper's frozen `C₁₀` cannot do.

The mechanisms partially overlap and partially do not. I will report my number as what it
is — a tool-substitution effect — and compare it to the paper's number only with this
caveat attached.

**How this prediction held up.** All three bullets above were borne out by measurement:

- The tool-swap arm did land well below the paper's savings (99.5% of control vs the
  paper's 13–50%), and running the paper's arms confirmed the cause was the *experiment*,
  not the system. Same engine, same tasks: compact = 43.0%.
- Paying for retrieval as a tool observation really is worse than free injection. It also
  costs a **measured ~875 tokens per turn** in tool schemas, which the paper's design
  cancels by construction — a term that simply cannot appear in its accounting.
- The mid-run targeted-query advantage was real but narrow. It showed up once, on `lp-sms`,
  where the frozen `C₁₀` did **not** contain the target file at all yet the tool-swap arm
  still found it — and it backfired on the same task, costing 236% of control because a
  nine-tool surface invited four separate searches.

One effect I did not predict: **a broad tool surface changes the model's policy, not just
its cost per call.** Nine tools present nine plausible next actions and the model explores;
two tools force convergence. No experiment that holds the tool set fixed can observe this.

---

## Things I am not reproducing (and why)

- **Q4 incremental maintenance** (the 8.7× graph / 25.4× vector update speedups). These
  are *conditional* speedups: they count only transitions where the incrementally-patched
  output matches an independently rebuilt target. That rebuild baseline is the expensive
  part and was explicitly out of scope for pass one. Worth knowing that only **15/33**
  graph transitions and **28/31** vector transitions even qualified for the headline
  median.
- **Q3 static vs live navigation** (4.7× median latency ratio). Conditional on the 63% of
  requests where the static provider reproduces the live server's normalized path/start-line
  set. Needs a live LSP baseline.
