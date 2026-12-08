# Utility and telecom bill extraction

A service that reads utility and telecom bills (PDFs with a text layer, image-only PDFs, images),
extracts the header and charge lines into the brief's schema, checks the arithmetic, flags anything
it cannot trust, stores everything in PostgreSQL and writes one JSON file per bill to `results/`.

Two modes, chosen by environment variables only:

| | What runs | Needs |
|---|---|---|
| **Default** (`docker compose up`) | rule-based extractor + Tesseract/RapidOCR + all verification | nothing: no key, no model, no network |
| **Optional LLM** (`LLM_PROVIDERS=...`) | the same, plus a model as a second, independent extractor | a hosted key (e.g. Groq) and/or a local Ollama |

The model never replaces the rules or the checks: its values must be printed on the page and agree
with the bill's arithmetic like any other (see [Models and providers](#models-and-providers)).

Design doc, with the options considered and the review log: [`docs/designs/2026-12-06-bill-extraction-mvp.md`](docs/designs/2026-12-06-bill-extraction-mvp.md).

## Run it

```bash
git clone <this repo> && cd agent-space-bills-v2
docker compose up --build
```

That starts Postgres, runs the Alembic migrations, starts the API on `:8000`, the review UI on
**http://localhost:8088**, and processes every file in `samples/` in the background (about a minute;
the scanned bill is the slow one). When it is done:

- `results/<bill>.json`: one file per bill
- `curl localhost:8000/api/health`: `ingest.done` / `ingest.failed`
- rows in Postgres (host port 5433, user/password/db `bills`, local-only credentials):

```bash
docker compose exec db psql -U bills -d bills -c \
  "select source_file, declared_total, is_arithmetic_valid, needs_review from document_headers order by 1"
```

No `.env` is needed. Every setting has a default (`.env.example` lists the names, with no values).

**Process one more bill** (e.g. one you have not seen):

```bash
cp /path/to/new_bill.pdf samples/ && docker compose restart api      # or:
docker compose run --rm api python -m app.cli process samples/new_bill.pdf
python -m app.eval   # (inside the container) field-by-field comparison with tests/golden
```

## Tests

```bash
docker compose run --rm api pytest -q          # 190 tests, ~1 min, needs the db service (started automatically)
docker compose run --rm api python -m app.eval --extract samples -v
```

| File | What it covers |
|---|---|
| `tests/test_normalise.py` | number formats (EU/EN/Indian grouping, brackets, `CR`, currency marks), dates (ISO, day-first, DE/FR months, 2-digit years, evidence for day/month order including `08/29/19`), units, currency, a bare `$` from US/CA/AU addresses (and two countries staying ambiguous) |
| `tests/test_extractor.py` | the sample traps: subtotal rows are not lines, EU quantities, no invented code, USD roaming outside the amount due, card layouts, taxes summed, OCR values never guessed |
| `tests/test_reconcile.py` | the main rule, tolerance without re-rounding (76.365 vs 76.37), absent vs unreadable components, foreign / excluded `adjustment_3`, running and per-section subtotals, tax rates on a printed base, balance forward, amounts due printed differently, a shifted decimal, corroboration and the review decision |
| `tests/test_review_fixes.py` | regressions for findings from the cross-model code reviews (strict grounding, label/amount pairs, ...) |
| `tests/test_golden.py` | extraction vs hand-written golden files: 01, 02, 03, 05 fully correct; 04 never silently wrong; the unseen bill 06 fully correct |
| `tests/test_synthetic.py` | generated bills in layouts none of the samples use: a table with the code after the price; a ledger with `@` rates, a sidebar, a bare `$` resolved to CAD by the postcode, a `payable to` issuer; each with a copy whose total is wrong |
| `tests/test_header_rules.py` | names that are page labels, amounts, dates or summary labels are rejected; `payable to`; the line above an address; labels stacked over values; names chosen only by position score below the review threshold |
| `tests/test_layout_lines.py` | a sidebar offset by half a line does not merge the rows beside it; bullets join their own row |
| `tests/test_openai_compat.py` | the OpenAI-compatible adapter on mocked Groq replies: JSON-mode fallback, 429 + Retry-After, refused (too large) requests, invalid JSON, timeouts, missing key, fall-over to Ollama, and the key never in errors, attempts or logs |
| `tests/test_vision_ocr.py` | the optional image model on OCR disputes: it may only pick one of the two engines' readings, a failing or rate-limited image model leaves the dispute (and the number) refused, the rules alone never call it, and it is off unless configured |
| `tests/test_ocr_cross_check.py` | the second OCR engine: number boundaries, picking the reading both engines share, disagreement refusing a number, agreement trusting one |
| `tests/test_providers.py` | provider rotation with fake providers (health, 429, timeouts, schema failures, cooldown), model values grounded or dropped, merge (agreement, disagreement, description alignment), a model filling lines the rules missed, malformed model output |
| `tests/test_schema.py` | migrations: the brief's columns exist, money columns are `NUMERIC` |

## Results on the six samples

Produced by `python -m app.eval` against `tests/golden/*.json`. The golden files were written by hand
from the printed bills, not from the service's output. *Correct* means the value matches what the
bill prints; *null* means the service left the field empty and flagged it; *silent wrong* is a wrong
value with no flag (the outcome the brief calls the worst).

| Bill | Fields | Correct | Null (flagged) | Wrong | Silent wrong | Low-confidence fields | Reconciles | Needs review |
|---|---|---|---|---|---|---|---|---|
| 01_grid_electricity_INR | 134 | 134 | 0 | 0 | 0 | 0 | yes | no |
| 02_borderless_electricity_EUR | 71 | 71 | 0 | 0 | 0 | 0 | yes | no |
| 03_multiunit_mobile_INR | 57 | 57 | 0 | 0 | 0 | 0 | yes | no |
| 04_scanned_water_INR | 65 | 47 | 11 | 7 | 0 | 34 | no | yes |
| 05_keyvalue_gas_CAD | 50 | 50 | 0 | 0 | 0 | 9 | no | yes |
| 06_sce_california_electric (unseen layout) | 123 | 123 | 0 | 0 | 0 | 5 | yes | yes |

### What each bill tested, and what happened

- **01 (bordered table, two pages):** the "Carried forward / Brought forward 4,818.51" rows become
  running-subtotal *checks*, not line items. Credits in brackets are negative. Line 9 has a code but
  no quantity or rate, so those stay null (not 0 or 1). The "State electricity levy @ 16%" is tax
  outside the lines; the "Pollution control cess" is printed as a line, so it stays a line.
  17/17 checks pass, including 16% of 4,769.74 = 763.16.
- **02 (no gridlines, German/English):** `1.287` is read as 1287 because the bill's own unambiguous
  numbers (`402,19`, `0,3125`) prove the European format. The description that wraps onto a second
  row is joined. Line 5 prints no code, so `classification_code` is null. `Monat` → `MONTH`.
  1697 × 0.0450 = 76.365 printed as 76.37 passes, because the comparison uses the tolerance and
  never re-rounds.
- **03 (mobile, figures at the foot):** "USD 18.40, invoiced separately … not part of the amount due"
  becomes `adjustment_3 = 18.40 USD`, shown in `reconciliation.components` as *not counted*. The usage
  summary (12.6 GB) and the budget projection (Rs. 790–880) are not amounts billed and are ignored.
  The account number is used as `recipient_id`, not the mobile number.
- **05 (key-value cards, French/English):** the cards are split at a column gutter into five lines;
  GST + QST are summed into `total_tax_amount` (21.33, matching the printed total). **The bill does not
  add up:** lines 142.48 + tax 21.33 + 96.40 − 96.40 = 163.81, but it prints 187.81. The service keeps
  187.81, sets `is_arithmetic_valid = false` and `needs_review = true`, and reports the diff of 24.00.
- **04 (scanned, skewed, watermarked):** see [What fails and why](#what-fails-and-why).
- **06 (a layout none of the brief's five use):** see [The unseen layout](#the-unseen-layout-bill-06).

## What fails and why

**04_scanned_water_INR is the bill that goes wrong, and it goes wrong loudly.**

1. The page has no text layer, so it is rendered at 300 dpi, deskewed (+2.25°, estimated on text-sized
   blobs only so the diagonal "DUPLICATE" stamp cannot pull the angle) and read twice by Tesseract;
   per word the more confident reading wins.
2. Tesseract still misreads this low-resolution, low-contrast scan: `HMW-2026-117452` → `HMNW-…`,
   `SWG-30` → unreadable, `(500.00)` → `(400.001`, `145.35` → `144.35`.
3. **A second OCR engine checks every word** (RapidOCR: PaddleOCR models on ONNX, bundled, CPU).
   Tesseract keeps both of its readings per word. A reading RapidOCR also produces is **agreed**:
   trusted even where Tesseract alone was unsure. That confirms 12.7500, 22.50, 24.70, 16.25 and
   (50.00). If RapidOCR read something else there, the word is **disagreed**, and a disagreed number
   is null with `ocr_engines_disagree:…`. That catches `144.35` (RapidOCR: 145.35) and `540,79`
   (RapidOCR: 540.75). Neither engine is trusted alone, so 145.35 and 540.75 stay null rather than
   taking one engine's word. The price is that `375.00`, which Tesseract read correctly, is also
   refused, because RapidOCR read `375:00`. On this page 76 words agree and 47 disagree.
4. Agreement is evidence, not proof: both engines read `(500.00)` as `(400.001` and `1,018.30` as
   `018.30`. Those are still refused, because the number-format rules (balanced brackets, no leading
   zero) and the arithmetic checks run after the cross-check. Any other OCR number under 70%
   confidence is null too (`unreadable_low_ocr_confidence:…`).
5. The **amount due is under the watermark**. No number is read there, so `declared_total` is null with
   `missing:declared_total`. The service does **not** fill it from the arithmetic (the computed total
   would be 1059.05, but that is a guess about what is printed).
6. OCR'd **text** fields that read wrong (`HMNW-2026-117452`, `THK-1`) still score low: confidence is
   OCR word confidence × the other factors, so they fall under the review threshold and are listed in
   `review_reasons` as `low_confidence:…`. The golden test checks that no wrong value is unflagged.
7. Result: 47/65 fields correct (46 without the second engine), the rest null or flagged,
   `is_arithmetic_valid = false` (`reconciliation_incomplete`), `needs_review = true`. To read more of
   this bill, the next step is a stronger primary engine (PaddleOCR server models, docTR) or a vision
   model behind the same adapter. `OCR_SECOND_ENGINE=none` turns the cross-check off.

### The unseen layout (bill 06)

`samples/06_sce_california_electric.pdf` is a published two-account US bill, added after the
brief's five and never used to name a rule. Before this round of work the rules read it badly:
issuer `"Amount due $451.25"`, recipient `"Page 1 of 8"` (both unflagged), date 2019-12-09, `$`
unresolved, the balance and payment missed, two garbled lines. The causes were generic, and so are the fixes:

| What went wrong | Root cause | Fix |
|---|---|---|
| ~10 charge rows read as one line | line grouping grew each row's extent with every word, so a sidebar printed half a line lower chained the rows together | a row is its words' median top/bottom; a word joins only with ≥ 50 % overlap |
| balance and payment not found | the card splitter cut `Previous Balance ...... $874.60` into two columns | split per row: a label with a lone amount stays whole |
| no charge lines | `qty unit x rate amount` rows with no column header fit neither tables nor cards | the ledger reader |
| issuer / recipient were an amount and a page label, unflagged | no check that a name looks like a name; uncovered text scored 0.85 | name validation, `payable to`, address block, ×0.75 for position-only names |
| 2019-12-09 | 2-digit-year dates were never counted as day/month evidence, so `08/29/19` proved nothing | a stand-alone `d/m/yy` slash date counts |
| `$` unresolved | a bare `$` had no fallback | address evidence, never a global default |
| tax 0, subtotals failing | `UUT` not a tax label; subtotals and tax-rate checks always ran from line 1 | lexicon; checks per section; the rate checked on the printed base |

Result: every field matches the hand-written golden file, 15 lines, and the bill reconciles
(440.58 + 10.67 tax + 874.60 − 874.60 = 451.25; every qty × rate, both sections' subtotals, the
tax rate and the balance forward check pass). It **still goes to review**, and should: every date has a
2-digit year (×0.7), the recipient `VALUED CUSTOMER` was found only by its position above the address,
and the sidebar breakdowns (`· $26.52 transmission charges`) are amounts it cannot place.

**Known limitations** (found in code review, not fixed): amounts in 0-decimal currencies (JPY) are not
recognised as money; a separate `CR` word after an amount is not read as a credit; a label glued to its
value (`Date:24-Nov-2026`) is not read; card titles that wrap onto two lines keep the first line only;
a ledger section that continues onto the next page without a priced row there is not followed; a rate
code printed only in a section heading (`Your rate: TOU-GS-1-E`) is not attached to the lines (null
rather than a guess).

## Architecture

```
samples/ ──► ingest ──► layout ─────────────► extract ───────────► assemble ──► reconcile ──► score ──► persist ──► results/<bill>.json
            sha256,     text layer             heuristic           brief columns  main rule,    confidence  Postgres,
            magic       (pdfplumber)           (always)            normalised,    line, sub-    per field,  one txn
            bytes       or OCR (deskew,       + LLM (optional,     cited words    total, tax    review
                        Tesseract x2 +         via adapter)        grounded       checks        decision
                        RapidOCR check)
```

- **Layout** (`app/layout/`): words with boxes. The text layer comes from pdfplumber (MIT). A per-page
  quality gate (too little text, or `(cid:` garbage) sends a page to OCR (`app/layout/ocr/`).
- **Extract** (`app/extractors/`): an extractor *proposes* values **as printed**, each citing the word
  ids it came from. The heuristic extractor is generic: labels come from a multilingual lexicon
  (`lexicon.yaml`: EN/DE/FR, no provider names). Charge lines are read one of three ways:
  - **tables:** found by a header row of column labels; cells are assigned by token type (unit word,
    numbers on either side of it, amount at the right);
  - **cards:** key-value boxes split at an aligned column gutter;
  - **ledgers** (`ledger.py`): no header, each row states its own arithmetic
    (`On peak  422 kWh x $0.09839  $41.52`). Sections close at a subtotal; a tax after the subtotal
    is tax outside the lines, anything before it stays a line. A sidebar right of the amount column
    is never read, and a section that only restates another (a usage chart) is dropped.

  Without a table header, cards and ledger both run and the bill's own arithmetic picks the reading
  it confirms more of. Summary lines are classified into balance, payments, balance forward (a
  check, never counted), taxes, amount due, or amounts outside the amount due.
- **Header** (`header.py`): a label's value is read beside it, or directly under it when the label is
  stacked over the value. A name is rejected if it is a page label, an amount, a date or a summary
  label. The issuer comes from a company suffix, then `payable to / remit to <Name>`; the recipient
  from a label, a salutation, then the line above a street + postcode block. A name chosen only by
  position (largest font, above an address) is scored ×0.75, so it always goes to review.
- **Currency:** a label, symbol or ISO code decides. A bare `$` with none of those is resolved from the
  parties' addresses (US state + ZIP → USD, Canadian postcode → CAD, Australian state + postcode →
  AUD); two countries, or none, leave `base_unit` null and flagged. `$` is never assumed to be USD.
- **Assemble** (`app/pipeline/assemble.py`): normalises (`app/normalise/`: per-document number locale
  decided by evidence, dates, units, ISO 4217) and **grounds** every value: the proposed text must equal
  the cited printed words, or the value becomes null (`ungrounded:…`). Payments are stored negative.
- **Reconcile** (`app/verify/reconcile.py`): the brief's rule within one minor unit, counting only
  base-currency components that are part of the amount due, plus qty × rate per line, running
  subtotals, tax rates and a printed tax total. It only *checks*: no value is ever changed.
- **Persist** (`app/pipeline/persist.py`): header, lines and per-field confidence in one transaction.
  The identity is the file's sha256, so reprocessing replaces the rows. `processing_runs` records each stage.

Schema: `migrations/versions/0001_initial.py`. Brief tables with exact column names, `NUMERIC` money,
plus `field_confidence` (score, page, bbox, text span, the signals) and `processing_runs`.

## Confidence: how it is computed and why to believe it

Every extracted field gets `confidence = source × parse × grounding × corroboration`:

| Factor | Value |
|---|---|
| source | 1.0 from the text layer; Tesseract's word confidence for OCR (the lowest over the field's words) |
| parse | 1.0 clean; 0.7 if something had to be assumed (ambiguous number locale, 2-digit year, ambiguous day/month with no evidence on the bill) |
| grounding | 1.0 the value equals the cited printed words; 0.8 OCR look-alike digits (O/0, l/1); otherwise the value is dropped to null |
| corroboration | 1.0 an arithmetic check covering the field passes; 0.5 only failing checks cover it; 0.75 both (e.g. a line whose qty × rate holds on a bill whose total does not); 0.85 nothing covers it (0.80 for OCR, so an OCR reading nothing confirms always goes to review) |

`needs_review` is true if any review reason exists or any field scores below **0.80**
(`REVIEW_THRESHOLD`). Why it is believable:

- No factor is the model's opinion of itself. Each one can be recomputed from the page and the numbers.
- A wrong value can only score high if it is **printed on the page** (grounding) **and** consistent
  with the bill's own arithmetic (corroboration). The remaining case is a bill that is itself
  wrong-but-consistent, which no extractor can detect.
- It is checked against the golden files: on the six samples no field with confidence ≥ 0.80 is wrong
  (`silent wrong = 0` above). Every wrong value from the scan scored below the threshold.

Each field's score, page, bounding box (0–1, top-left origin) and text span are in the JSON
(`confidence`, `provenance`) and in the `field_confidence` table.

## Review UI

http://localhost:8088 (React + TypeScript, Inter, served by nginx, which proxies `/api`):

- **Landing page** (`/`): what the service does, live counts from the running service, the pipeline
  (read → extract → verify → flag), and the sample results table. "Open bill review" goes to `#/bills`.

- **List:** every bill with its "reconciles" and "review" badges, plus an upload dropzone for a new
  bill (processed synchronously).
- **Bill page:** the page image with a box around every extracted field, coloured by confidence
  (green ≥ 0.80, amber ≥ 0.50, red below). Click a box or a row to link them. Tabs:
  - **header**;
  - **lines**;
  - **checks**: each component, counted or not and why, and every arithmetic check with expected vs
    printed;
  - **reasons**.

  The computed total sits next to the printed one with the difference.

## Models and providers

Every model sits behind an adapter (`app/adapters/`), and the set of models is configuration only:

| `LLM_PROVIDERS` | What runs |
|---|---|
| *(empty, default)* | the rule-based extractor only. No network, no key |
| `ollama` | plus a **local** model through Ollama (`OLLAMA_BASE_URL`, `OLLAMA_MODEL`, default `qwen2.5:3b`) |
| `openai_compat` | plus any **OpenAI-compatible** endpoint: **Groq**, OpenAI, OpenRouter, Gemini's OpenAI endpoint, or a self-hosted vLLM / LM Studio. Only `OPENAI_COMPAT_BASE_URL` / `_MODEL` / `_API_KEY` differ |
| `openai_compat,ollama` | hosted first (e.g. Groq), local Ollama when it is down, rate-limited or not configured |

Either provider works on its own; neither is needed for `docker compose up`.

**When the model runs (`LLM_MODE`).** Setting `LLM_PROVIDERS` alone does not send the samples to the
model: the default `LLM_MODE=on_demand` reads every bill with the rules and the model runs only when
the bill page's "Check with model" button asks for that one bill (this keeps a free tier under its
rate limit). Set `LLM_MODE=auto` to send every bill to the model as it is processed, as in the
commands below.

**Image model for scans (optional).** `OPENAI_COMPAT_VISION_MODEL` names a model on the same
OpenAI-compatible endpoint that can read images. On a scanned page it gets the page image with the
words the two OCR engines read differently marked, and copies what is printed there. It is not shown
the engines' readings, and its reading is used only when it equals one of them, so two independent
readers agree on the characters. A reading neither engine produced is never used: the word stays
disputed and a number made of it stays null. The review reason
`pageN:ocr_disputes_settled_by_model_X_of_Y` says how many it settled. Off by default; the committed
results do not use it.

**Groq (hosted, fast).** Groq is used through its OpenAI-compatible endpoint with the adapter above,
not a vendor SDK: SDKs retry 429/5xx on their own, which would hide a failing provider from the
router and delay the fall-over. Nothing to install. Put the key in `.env` (git-ignored), never in a
committed file:

```bash
# .env
LLM_PROVIDERS=openai_compat,ollama           # or just openai_compat
LLM_MODE=auto                                 # every bill goes to the model (default: on demand)
OPENAI_COMPAT_BASE_URL=https://api.groq.com/openai/v1
OPENAI_COMPAT_MODEL=<a model id from your Groq console>
OPENAI_COMPAT_LABEL=groq                      # the name shown in processing_runs.providers_tried
OPENAI_COMPAT_API_KEY=<your Groq key>
OPENAI_COMPAT_TIMEOUT_S=60                    # optional; the global 300 s is sized for CPU Ollama
```

Then run `docker compose up` (add `--profile llm` to also start the local Ollama fallback). The
adapter asks for structured output (`json_schema`) and, if the model does not support it, switches to
JSON mode for the rest of the run. Groq's free tier limits tokens per minute, so a long bill may get a
429 or a "request too large": see rotation below. For on-premise use, the same three variables point
at a vLLM or LM Studio server; the code does not change. The Groq path has been run live on the
samples and is covered by mocked tests; the committed `results/` come from the keyless default run.

**Ollama (local).**

```bash
# local model in Docker (downloads ~2 GB once; the api waits for it before processing)
LLM_PROVIDERS=ollama LLM_MODE=auto docker compose --profile llm up --build

# an Ollama already running on the host
LLM_PROVIDERS=ollama LLM_MODE=auto OLLAMA_BASE_URL=http://host.docker.internal:11434 docker compose up

# a self-hosted OpenAI-compatible server (vLLM on-prem: just a different base URL, no key)
LLM_PROVIDERS=openai_compat LLM_MODE=auto OPENAI_COMPAT_BASE_URL=http://vllm.internal:8000/v1 \
  OPENAI_COMPAT_MODEL=qwen2.5-7b-instruct docker compose up
```

Verified against a local Ollama with `qwen2.5:3b`. It takes about 135 s per bill on a laptop CPU,
so `PROVIDER_TIMEOUT_S` defaults to 300 in compose.

**How the model is used.** The model is a *second, independent extractor*, not the decision maker:

- **Input:** it sees the page as numbered lines and must copy each value with the id of the line it
  is printed on.
- **Grounding:** each copied value is located among that line's words. A value that is not printed
  there is dropped to null (`ungrounded:…`). A hallucinated id or a shifted digit cannot reach the
  database.
- **Merge, field by field:**
  - The two extractors agree → corroboration 1.0. This applies to text-layer fields only: on a scan
    both read the same OCR words, so agreement is not independent.
  - They disagree → the rule-based value is kept, the field scores 0.5 and gets a review reason.
  - Only the model found it → the model's grounded value is used. This is what makes unseen layouts
    work.
- **Line-level disagreements:** a disagreement on lines whose values the bill's own arithmetic
  already proves (every check passes) is kept as an informational note, not a review.

**Rotation: how the service decides a provider is unavailable.**

- **Unavailable:** the health probe fails (Ollama: `GET /api/tags` lists the model; OpenAI-compatible:
  `GET /models`, 3 s timeout, cached 60 s), with the reason recorded: not configured, key not set,
  key rejected, unreachable. It also becomes unavailable after a 401/402/403/429/5xx, a timeout, an
  unexpected reply structure, or two schema-invalid replies (Groq's `json_validate_failed` counts as one).
- **Cooldown:** it is then skipped for `PROVIDER_COOLDOWN_S` (300 s), or for the `Retry-After` a 429
  carries when that is shorter, and the next provider in `LLM_PROVIDERS` is tried.
- **A refused request is not an outage:** a 400/413/422 (e.g. a prompt over the free tier's size) sends
  *this* document to the next provider without cooling the provider down for the next one.
- **Audit trail:** every attempt (name, ok, error, ms) is stored in `processing_runs.providers_tried`.
  Errors carry status codes and provider error codes only, never response bodies or the key.
- **Startup:** with a local model still downloading, ingest waits up to `PROVIDER_STARTUP_WAIT_S`.

**A document half-processed when a provider fails:**

- Nothing is written to the result tables until a single transaction at the end, and the layout and
  OCR are cached on disk by file hash.
- A provider failing mid-document just moves to the next provider.
- If all fail, the document is finished with the rule-based result and the reason `llm_unavailable`.
- If the process dies, the `processing_runs` row stays at its last stage (`layout_done`,
  `extracted`), and processing the file again redoes it from the start. The file's sha256 is its
  identity, so it never duplicates.

## Failure modes

| Situation | What the service does |
|---|---|
| Text layer empty or garbled (`(cid:…)`) | the per-page quality gate sends the page to OCR (`page1:no_text_layer` / `text_layer_garbled`) |
| Text layer present but not what the image shows | with `LAYOUT_VERIFY_TEXT_LAYER=true` the page is OCR'd too. If the two readings share < 60% of tokens, the layer is not trusted: the page uses OCR and is flagged `text_layer_mismatch_<overlap>` |
| Mixed languages (DE/EN, FR/EN on one bill) | labels come from a multilingual lexicon; bilingual labels (`Facture / Bill No.`) take the value after the last label; descriptions keep both languages |
| A decimal dropped or shifted (`4818.51` → `481851`, `1.059.05`) | malformed numbers are refused at parse time. A well-formed but wrong number breaks a line check (qty × rate), a running subtotal or the main rule, and the fields those checks cover drop to 0.5 confidence. A model's copy must also equal the printed words |
| A figure the bill prints but cannot be read | null with `unreadable:<field>` (never 0, never computed), `is_arithmetic_valid=false` (`reconciliation_incomplete`) |
| The bill's own figures don't add up (sample 05) | stored as printed, `is_arithmetic_valid=false`, the diff in `reconciliation` |
| A model provider stops answering | see [rotation](#models-and-providers): next provider, else the rules only with `llm_unavailable`; nothing half-written |

## Keys and secrets

- No key is required. The only secret the service can use, `OPENAI_COMPAT_API_KEY` (a Groq key, for
  example), is read from the environment (`app/config.py`, a `SecretStr` that is never logged) and has
  no default. It is sent only as the `Authorization` header to the configured base URL; a test checks
  it never appears in errors, `providers_tried` or logs.
- `.env` is git-ignored; `.env.example` lists names only. The Postgres credentials in
  `docker-compose.yml` are local-only defaults for a container that is not exposed beyond the host.
- `gitleaks` runs as a pre-commit hook (`.pre-commit-config.yaml`) and over the whole history before
  each push (`gitleaks git .`: no leaks).
- If a key ever reached a commit: revoke it at the provider first (the history is already public to
  anyone who cloned), then remove it from history (`git filter-repo`), force-push, and tell everyone with a clone.

## Deterministic or model-based, and cost at 10,000 bills

| Path | Latency per bill (measured here) | 10,000 bills |
|---|---|---|
| Rules, text layer | ~1 s, one CPU core | ~3 CPU-hours, no per-document cost |
| Rules + OCR (scanned page, two engines) | ~18 s per page | ~50 CPU-hours for all-scanned |
| + local 3B model on CPU | ~135 s | ~375 CPU-hours. On one GPU (7B model, ~5–10 s per bill) it's ~15–30 GPU-hours |
| + hosted model | ~5–15 s | roughly $10–$100 depending on model and prompt size (~6k tokens in, ~1k out per bill); an estimate, not measured |

The deterministic path stays in every configuration:

- **Verifier:** grounding, normalisation and the arithmetic checks are deterministic, whatever
  proposed the values.
- **Common layouts:** they cost nothing to run with rules.
- **The model:** it earns its cost on layouts the rules miss, which `needs_review` and
  `line_items_from_model` make visible.
