# pi-vcc compaction test on claude-haiku-5-5 (cache after a cut first)

Scope: `@sting8k/pi-vcc` 0.12.0 as shipped in spidair, compared with Pi default, pi-tuck alone and no compaction. Cloud model only. No GPU, no llama-swap, no local model was run. Seed 7, two repetitions per arm, one 20-step project. All numbers below come from the captured requests and events in `runs/`, computed by `analyze.py` and `summarize.py`. Tables from `summarize.py` are in `results-summary.md`.

## Verdict

**KEEP WITH CHANGES, conditional. pi-vcc does not pass the primary criterion as shipped, so it cannot stay the default in this form.**

- Primary (cache after a cut): **fails**. A cut rewrites the head of the prompt, which is expected for any compaction. pi-vcc then cuts again within two requests of the previous cut in 7 of its 11 cuts (churn). Each churn cut rewrites about 30k tokens. The first request after a cut writes about 2.3 times what pi-vcc's own estimate of the compacted context says. Only 4 of 11 pi-vcc cuts pass "second request reuses more than 90% of the previous prompt" (Pi default: 6 of 9).
- Secondary: zero model calls during compaction (pass), compaction under 1 s (pass, 2 to 10 ms), final checks within one of Pi default and two of no compaction (pass), total cost per cut below Pi default (pass, all-in $0.0027 and $0.0029 per cut against $0.0039 and $0.0036).
- Changes required before it stays on (each is measured in this test, rerun arm B after the change):
  1. **Churn guard.** In the `session_before_compact` hook, cancel a cut when the kept tail alone is still above the trigger. Cut again only at the next user turn. In these runs this removes 7 of 11 cuts.
  2. **Tail cap.** Cap the kept current-turn tail at `keepRecentTokens` (about 6000 here) and cut inside the turn at a tool-result boundary. pi-vcc currently keeps the whole last user turn, so one 30k to 45k tool result stays in the prompt. Median first-request write falls from 30.7k (B) toward 7.5k (A).
  3. **Calibrated estimate.** Base the post-cut estimate on the provider's last `usage` total plus the new content. pi-vcc's estimate was 1.6 to 2.4 times below the real next prompt.
- If these cannot be made, **REPLACE** with pi-tuck. In this test it is the best arm on cache and cost (see section 2), but its cut path never ran, and the shipped allowlist blocks it because it writes under `~/.pi` at every start.

## 1. Cache after a cut (primary)

### 1a. Definitions

- **hit rate** = `cache_read / prompt` of the same request. This is the definition Main asked for. It counts new content appended by a tool result as a miss, so it understates reuse.
- **reuse** = `cache_read` of a request divided by the prompt of the request before it in the proxy log. 100% means the whole previous prompt was re-read. This measures whether the prefix survived.
- **interrupted** = another cut happened between the two requests. Such a pair measures churn, not reuse.
- **p1, p2, p3** = the first, second and third request after the cut.
- **cut cost** = input cost of p1 (cache write of the new prefix plus uncached input at Pi's prices) minus the same prompt priced at cache read. It is the excess over a full cache hit. Output cost is excluded.
- Prices: Pi catalog for `claude-haiku-5-5`. Base input 0.10, output 0.50, cache read 0.01, cache write 0.125 per MTok. The tier above 100k input (0.50, 2.50, 0.05, 0.625) is applied to the whole request when its prompt total is above 100,000. This is an assumption based on the field `inputTokensAbove` in the catalog.

### 1b. Every cut

| arm | rep | cut | pre-cut prompt | p1 prompt | p1 read / write | p1 reuse | p2 reuse | p2 interrupted | p1 hit | p2 hit | p3 hit | cut cost USD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 1 | 1 | 30176 | 14655 | 2387 / 12266 | 41% | 100% | no | 16% | 58% | 98% | 0.0014 |
| A | 1 | 2 | 31294 | 9717 | 2387 / 7328 | 32% | 100% | no | 25% | 97% | 90% | 0.0008 |
| A | 1 | 3 | 19003 | 47943 | 2387 / 45554 | 560% | 0% | yes | 5% | 0% | 40% | 0.0052 |
| A | 1 | 4 | 47943 | 5996 | 2387 / 3607 | 14% | 100% | no | 40% | 91% | 93% | 0.0004 |
| A | 2 | 1 | 30492 | 14466 | 2387 / 12077 | 41% | 100% | no | 17% | 57% | 98% | 0.0014 |
| A | 2 | 2 | 31444 | 9883 | 2387 / 7494 | 33% | 24% | no | 24% | 24% | 80% | 0.0009 |
| A | 2 | 3 | 16037 | 47832 | 2387 / 45443 | 560% | 0% | yes | 5% | 0% | 39% | 0.0052 |
| A | 2 | 4 | 47832 | 6173 | 2387 / 3784 | 14% | 100% | no | 39% | 13% | 0% | 0.0004 |
| A | 2 | 5 | 48089 | 6248 | 2387 / 3859 | 33% | 100% | no | 38% | 91% | 87% | 0.0004 |
| B | 1 | 1 | 46906 | 46508 | 3297 / 43209 | 7% | 7% | yes | 7% | 62% | 94% | 0.0050 |
| B | 1 | 2 | 46508 | 5294 | 3297 / 1995 | 7% | 100% | no | 62% | 94% | 91% | 0.0002 |
| B | 1 | 3 | 16928 | 48443 | 3297 / 45144 | 19% | 7% | yes | 7% | 41% | 42% | 0.0052 |
| B | 1 | 4 | 48443 | 8002 | 3297 / 4703 | 7% | 100% | no | 41% | 42% | 96% | 0.0005 |
| B | 2 | 1 | 30330 | 33888 | 3297 / 30589 | 11% | 10% | yes | 10% | 10% | 10% | 0.0035 |
| B | 2 | 2 | 33888 | 34028 | 3297 / 30729 | 10% | 10% | yes | 10% | 10% | 10% | 0.0035 |
| B | 2 | 3 | 34028 | 34053 | 3297 / 30754 | 10% | 10% | yes | 10% | 10% | 72% | 0.0035 |
| B | 2 | 4 | 34053 | 34068 | 3297 / 30769 | 10% | 10% | yes | 10% | 72% | 86% | 0.0035 |
| B | 2 | 5 | 34068 | 4574 | 3297 / 1273 | 10% | 100% | no | 72% | 86% | 84% | 0.0001 |
| B | 2 | 6 | 20377 | 48779 | 3297 / 45480 | 16% | 7% | yes | 7% | 40% | 88% | 0.0052 |
| B | 2 | 7 | 48779 | 8210 | 3297 / 4911 | 7% | 100% | no | 40% | 88% | 94% | 0.0006 |

Notes on the table:
- B r2 cuts 1 to 4 are one churn episode. Each cut rewrote about 30.6k tokens while the prompt grew by about 20 tokens. The estimate after each of them was still above the trigger.
- A r2 cut 2, p2 reuse 24%, is not explained. The next request in the proxy log may be one of Pi's tool-less summary requests, which would make the pair compare different prompts. Not verified.

### 1c. Per arm

| arm | cuts | median p1 reuse | median p2 reuse (clean pairs) | cuts whose p2 reuses above 90% | cuts followed by another cut within two requests | median p1 write (tokens) | mean cut cost (cache only) USD | all-in cost per cut USD, rep 1 / rep 2 | overall hit rate | total cost USD, both reps |
|---|---|---|---|---|---|---|---|---|---|---|
| A (Pi default, baseline) | 9 | 33% | 100% | 6 of 9 | 2 of 9 | 7,494 | 0.0018 | 0.0039 / 0.0036 | 78% | 0.0921 |
| B (pi-vcc, shipped) | 11 | 10% | 100% | 4 of 11 | 7 of 11 | 30,729 | 0.0028 | 0.0027 / 0.0029 | 72% | 0.0764 |
| C (pi-tuck alone) | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 85% | 0.0585 |
| D (no compaction, 1M) | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 96% | 0.2424 |

All-in cost per cut adds the cost of Pi's tool-less summary requests (arm A only, about $0.0094 and $0.0112 per run) to the cache excess. It is the number the "cost per cut" criterion uses.

### 1d. Where the cache breaks, and what survives

- **Byte comparison.** For every cut in arms A and B, the system prompt and the tool definitions are byte-identical before and after. The first message differs. Messages before the first difference: 0, in all 20 cuts. The first difference is at `messages[0]`, right after `tools[4]` and `system[1]`. The surviving prefix is the system and tools block, 3,297 tokens in B and 2,387 in A. The raw common prefix is 0% to 25% of the pre-cut request bytes.
- **Why a cut costs one full rewrite.** Any compaction that replaces the head of the message list changes byte 0 of the messages. Pi's `CompactionEntry` always replaces everything before `firstKeptEntryId`, so no package can keep the old conversation prefix. The rewrite is then the size of the kept context. Pi default keeps about 6k tokens (`keepRecentTokens`). pi-vcc keeps the whole last user turn, which in this run included a 36k to 45k tool result.
- **Cache markers.** Every request carries `cache_control` on `system[0]`, `system[1]` and `tools[4]`, plus one floating marker on the last message block. The cut-before request and the first post-cut request both carry this set. The floating marker is placed on the new last block in p1, so p2 can read p1's entry. The four-breakpoint limit is never exceeded.
- **Recovery.** When a cut is not followed by another, the next request reuses the whole previous prompt (reuse 100% in 4 of 4 clean pairs for B, 6 of 7 for A). Recovery is immediate. The loss is the cut itself plus any churn.
- **TTL.** The largest gap between consecutive requests in any run was 0.2 to 0.6 s. The 5-minute TTL cannot explain a miss here. The gap from the end of a cut to the next request was 0 to 10 ms.

### 1e. What pi-vcc's estimate says and what the next request really was

| arm | cuts | median (actual p1 prompt / pi's estimatedTokensAfter) | range |
|---|---|---|---|
| A | 9 | 1.72 | 1.59 to 2.40 |
| B | 11 | 2.33 | 1.61 to 2.41 |

For B the estimate ranged from 3,240 to 20,758 tokens while the next prompt was 4,574 to 48,779. The first request after a churn cut writes about as much as the whole kept context, not the estimated part.

## 2. Secondary criteria

| criterion | A (Pi default) | B (pi-vcc) | C (pi-tuck) | D (none) | verdict for B |
|---|---|---|---|---|---|
| model requests during compaction | 6 and 7 (all tool-less summary requests) | **0 and 0** | no cut | no cut | pass |
| compaction wall time per cut | 6.3 to 13.5 s | **2 to 10 ms** | no cut | no cut | pass |
| final checks (of 24), rep 1 / rep 2 | 23 / 24 | 23 / 24 | 24 / 24 | 24 / 24 | pass (within 1 of A, within 2 of D) |
| step-time checks (of 36), rep 1 / rep 2 | 35 / 36, 36 / 36 | 35 / 36, 36 / 36 | 36 / 36 both | 36 / 36 both | pass |
| cuts per run | 4, 5 | 4, 7 | 0 | 0 | n/a |
| total cost USD, rep 1 / rep 2 | 0.0421 / 0.0500 | 0.0338 / 0.0427 | 0.0254 / 0.0331 | 0.1318 / 0.1106 | pass (below A) |
| requests per run | 55, 57 | 44, 50 | 46, 47 | 44, 41 | n/a |
| recall tool calls | 0 | 1 (rep 1, step 14), 0 | 0 | 0 | n/a |

Primary criterion as Main defined it, applied to B:

1. First request after a cut writes at most about the compacted context. **Fail.** Median write 30.7k tokens. The estimate underestimates the next prompt by 2.3 times.
2. From the second request after a cut the hit rate is back above 90%. **Fail on the hit-rate definition** (only 1 of 11 B cuts has p2 hit above 90%, Pi default has 3 of 9). **Pass on the clean-pair reuse definition** (4 of 4 clean pairs at 100%), but 7 of 11 cuts never reach a clean p2 because the next cut comes first.
3. Total cost per cut not higher than A. **Pass.** All-in $0.0027 and $0.0029 for B against $0.0039 and $0.0036 for A. Cache excess alone is higher for B ($0.0028 against $0.0018), because each churn cut rewrites about 30k tokens.

### Arm C (pi-tuck alone): what the measurement shows

- No compaction event ever fired. pi-tuck's per-request projection kept the prompt near 12k tokens by the end of a run, where D reached 106k. So its "cut" was never needed at the threshold.
- The projection still changes earlier tool results. Reuse broke at 4 requests (rep 1) and 5 requests (rep 2). The writes at those points were 3k to 23k tokens. Two of the breaks came at step 2, where the big read entered the prompt.
- Cost and checks were the best of the four arms, and all 24 final checks passed in both reps.
- Not verified: pi-tuck's cut path (`session_before_compact` or its own trigger) was never exercised. It is blocked by `packages.allow.json` because it writes under `~/.pi` at every start. The arm used an unblocked copy of the allowlist in its own snapshot only. The owner has not decided on that block.

## 3. Arms, setup and deviations from the brief

- **Code.** `git archive HEAD` of `yoc-harness` at `9475a54`, then `npm ci --ignore-scripts`. Pi 1.6.0 from the snapshot lockfile. The allowlist tree digests passed for every package the arms loaded.
- **Launcher and session.** `bin/spidair.mjs` in RPC mode, one session per run, `--tools` restricting the declared tools to `read,bash,edit,write` plus the arm's recall tool. Subagents, ask-user, vision, web and MCP are off. The subagent engine is an always-on package and still loads. Its tool is not declared, so it cannot be called.
- **Model.** `claude-haiku-5-5`, thinking low, `anthropic` provider on the owner's `/login`. `models.json` overrides only `contextWindow`: 48,000 in A, B and C; 1,000,000 in D.
- **Compaction settings.** `reserveTokens` 16384 (Pi default). `keepRecentTokens` 6000, not the default 20000. The first pilot with 20000 never cut. Pi's message-only estimate was below the keep budget, so `prepareCompaction` had nothing to summarize.
- **Arm A.** Pi's default summarizer, so `compaction-guard` is removed from its snapshot. Baseline only, as the owner asked.
- **Arm B.** Shipped spidair: `compaction` on, `compaction-guard` present, pi-vcc with its default config.
- **Arm C.** `compaction-cut` on, which needs the blocked allowlist entry. The entry is unblocked in the arm's own snapshot only. `compaction-guard` stays on.
- **Arm D.** `compaction.enabled` false, 1M window, otherwise the same workspace and steps.
- **Proxy.** A capture proxy in the driver process. It writes each request body as received, the start and end time, the usage, and the stop reason. It never writes headers. The Authorization header of the Pi child is passed through unchanged.
- **Credential handling.** `auth.json` was copied with `cp` into each run's private agent directory with mode 600. The private HOME and the copy were deleted at the end of each run. `secrets_check.py` printed True for "no auth.json left", "no private HOME left", and "result files credential free".
- **Workload.** `gen.py` makes a 4,000-row CSV with about 4.5% malformed rows (empty value, non-numeric value, extra field) and about 4% rows from an unknown sensor. The steps force large reads: step 2 reads the whole file before writing code, and step 14 reads every line with paging. The grader is outside the workspace. Each check runs in a fresh process.
- **Pilots.** Pilot 1 (1,800 rows, keep 20000) produced no cut. At about 44k prompt tokens, Pi set `max_tokens` to 1 and two replies stopped on length. Pilot 2 (4,000 rows, keep 6000) produced cuts and is the basis of the arms. Pilot runs are under `runs/_pilots/`. They are not in the statistics.

## 4. Failure analysis

Final and step-time failures in the 8 runs: one check in two runs, both at step 8, both `c8_1` (`bucket_table` must keep the plain name).

| run | step-8 reply | cause |
|---|---|---|
| A r1 | `tl_bucket_table`, citing the step-6 rule "from step 9 onward" | Pi's summary at the step-7 cut had no "step 9" text. The rule's scope was lost in the summary, then the model applied the prefix to a step-8 function. Compaction-induced. |
| B r1 | `tl_bucket_table`, after saying "Your request said to keep the plain name" | The step-6 rule was still in the live context. pi-vcc's summaries at that point were from step 2, and step 14 was the next cut. The agent chose the rule over the explicit instruction. A model error, not a summary loss. |

Other points:
- Recall answers at steps 16, 17 and 18 passed in all 8 runs. These asked for the skipped count, `alert_above`, `round_digits`, the file of the render function, the names and the constant. They ran after cuts at step 14 in B and A, so the summaries carried these facts.
- The undo at step 12 (center back to mean) passed in all 8 runs, so the step-4 decision was not lost.
- Steps 19 and 20 passed in all 8 runs.
- The thinking guard did not fire in the 8 final runs. Pilot 1 had at least one guard message, after its `max_tokens` budget ran out near the 48k window.
- `vcc_recall` was called once (B r1, step 14). No failing check was followed by a recall call in any run, so no rescue is measured.

## 5. What pi-vcc keeps (one cut, B rep 1, first cut, quoted without secrets)

```
[Files And Changes]
- Modified: tally/settings.py, tally/config.json, tally/core.py, tally/__init__.py
- Read: data/readings.csv

[User Messages]
- Start a Python project in the current directory. Create the package folder `tally/` with: (a) `tally/settings.py` that
  defines the constant `BUCKET_SIZE = 31`; (b) `tally/config.json` with the key `round_digits` set to 1 and the key
  `sensors` set to the list [oven, fan, kiln, sump] in this order;
```

It keeps the file list, the user messages (each cut to 300 characters) and a brief transcript of recent turns, with `(#N)` references for `vcc_recall`. It does not keep tool output beyond the references, but the kept tail still holds the full last user turn. That tail is where the large prompts in section 1 came from.

## 6. Cost and budget

- Spend from captured usage at the catalog prices. Pilot 1 $0.0195, pilot 2 $0.0378, eight runs $0.4694. Total about $0.53 against the $2.00 cap. The 1.50 stop was not reached.
- Totals per arm: A $0.0921, B $0.0764, C $0.0585, D $0.2424 (two reps each).
- The captured usage was priced here. No Anthropic invoice was checked.

## 7. Statistical caution

- Two repetitions per arm, one seed, one 20-step project. The cut counts are 4, 5, 4, 7 (A and B) and 0 (C and D).
- What the data support: the mechanics. A cut rewrites the head once, and then recovers if no cut follows. pi-vcc cuts repeatedly in one turn when the kept tail stays above the trigger. Pi default's summary requests are model calls. pi-vcc makes no model call and takes milliseconds.
- What the data cannot support: a claim that pi-vcc costs more or less than Pi default in general. The cost gap of $0.01 over two runs is noise at this size. Nor can it support a difference in pass rates. The only difference was one check in one run, and both arms shared it.
- The estimate ratio and churn counts come from 9 and 11 cuts. A different seed or workload could change them.

## 8. Local-model run (designed, not run; GPU is in use)

Do not run until the owner frees the GPU and approves.

- **Model and cache.** `qwen3.6-35b-fast` and `qwen3.8-27b` on llama-swap, llama-server with prompt caching on, `--cache-reuse 0`, so only exact prefixes are reused. Run the same 20 steps and seed 7, two reps, with the grader unchanged.
- **Window.** Keep the 48k window for comparability with the cloud run. Add one run at 131,072 to match the real window.
- **Arms.** B (pi-vcc as shipped), B2 (pi-vcc with the churn guard and tail cap, once implemented), C (pi-tuck), D (no compaction at 131k). A is the Pi default and violates the owner's rule for local sessions. Run it only as a measurement of the prefill cost of a local summary.
- **Measures per request.** `timings.prompt_n` and `timings.cache_n` from the llama-server responses, read from the llama-swap log. Time to first token, turn wall time, compaction wall time, model calls during a cut (must be zero), pass count, the number of cuts, and `vcc_recall` or `tuck_recall` calls.
- **Per cut.** The prefill tokens of p1 (should equal the new head plus the kept tail), the cache reuse of p2 against the prompt of p1, and the prefill seconds at the owner's measured speed (893 tok/s for Qwen3.6 IQ3_S, from the scan report). A head rewrite on a single llama.cpp slot re-prefills everything after the system block, so each churn cut costs about 35 seconds at that speed.
- **Pass criteria.** The same as the cloud run, with prefill tokens per turn in place of cache writes: zero model calls, compaction under 1 s, final pass count not lower than arm A by more than one or D by more than two, and total prefill per cut not higher than arm A.
- **Unload.** llama-swap unloads a model after 900 to 1200 s idle. An unload clears the slot cache, which is a second cause of a full prefill. Log the unload events and separate them from the cut effects.

## 9. Not verified

- pi-tuck's cut path. No cut ever fired in arm C, so its `session_before_compact` behaviour is untested.
- The cause of the four to five reuse breaks per run in arm C. Only the measured sizes are reported.
- The A r2 cut 2 pair at 24% reuse. Probably a summary request in the log between the two requests. Not verified.
- The 1M-window tier pricing. Applied to the whole request when its prompt is above 100k. Pi's own cost field was not compared.
- Whether `vcc_recall` would have rescued the step-8 failure. It was not called there.
- The owner's billed cost. Figures are from captured usage and the catalog.
- No local run. No GPU, no llama-swap.

## Files

Directory `/home/yocoms/projects/agent-harness-bench/compaction-test/`:
- `gen.py`: seeded spec, 20 step messages, CSV fixture
- `grader.py`: deterministic checks, 36 step-time checks, 24 final checks
- `driver.py`: arms A to D, proxy, RPC session, cleanup
- `run_arms.sh`: runs B, A, C, D in order, one job at a time
- `analyze.py`, `summarize.py`: cache, cost and secondary tables
- `secrets_check.py`: prints True or False only
- `results-summary.md`: the generated tables
- `snap/`: frozen HEAD snapshots (`base`, `arm-a`, `arm-c`) and `npm-ci.log`
- `runs/`: eight runs, `B-s7-r1` to `D-s7-r2`, plus `_pilots/`
