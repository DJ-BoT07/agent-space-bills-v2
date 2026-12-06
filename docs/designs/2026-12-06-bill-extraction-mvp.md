# Utility and telecom bill extraction MVP (Agent Space Round 2)

- **Date:** 2026-12-06   **Status:** In review (Goldfish passes done, awaiting owner sign-off)
- **Owner:** Digvijay   **Repo:** `agent-space-bills` (new, this folder: `C:\Users\salun\Desktop\Agent Space`)
- **Brief:** `Agent-Space-Round-2-Assignment.pdf` (5 pages) + 5 sample bills. §2.1 restates the parts of
  the brief the code must follow, so this doc can be read on its own.

## 1. Problem

We need a service that reads utility and telecom bills (PDF with a text layer, image-only PDF, or image).
It pulls the header and charge lines into a fixed schema, normalises the values, checks the arithmetic,
flags anything it cannot trust, stores the result in PostgreSQL and writes `results/<name>.json`.
`docker compose up` from a clean clone, **with none of our keys**, must do all of this. At Round 2 the
service runs live on 1-2 bills we have not seen, so it must not be tuned to the five samples.

**Deadline conflict:** the brief and the email subject say **Wed 9 Dec 2026, 23:59 IST**, but the email
body says **Mon 7 Dec**. We plan so that a submittable slice exists by 7 Dec night (phases 0-4 in §7), and
we email Aditya today to confirm.

### 1.1 What the samples contain (hand-checked with `Decimal`)

| File | Layout | Traps found | Reconciles? |
|---|---|---|---|
| 01_grid_electricity_INR | bordered table over 2 pages, 17 lines | "Carried forward / Brought forward 4,818.51" rows are subtotals, **not line items**. Credits are printed in brackets `(45.00)`. Line 9 has a code but no qty/rate (qty must be null, not 1). The "State electricity levy @16%" (763.16) is a tax outside the lines → `total_tax_amount`. The "Pollution control cess" is a charge line, so it **stays a line**. | Yes: 2310.50 − 2000.00 + 4769.74 + 763.16 = **5843.40** |
| 02_borderless_electricity_EUR | whitespace columns, DE/EN | EU numbers: `1.287` = 1287 and `402,19` = 402.19. The line 4 description wraps over 2 rows. **Line 5 has no code** (null, don't invent one). `Monat` → `MONTH`. The date `24.11.2026` is day-first. `Kunden-Nr` is the customer id and `Zaehler` is the meter, not the id. 1697 × 0.0450 = 76.365 is printed as 76.37 (half-up). | Yes: 12.40 − 255.00 + 784.62 + 149.08 = **691.10** |
| 03_multiunit_mobile_INR | table + foot blocks | **USD 18.40 roaming is "not part of the amount due"** → `adjustment_3=18.40 USD`, excluded from the sum. The usage summary (12.6 GB, 243 min) is not line quantities (the line says 2.6 GB). The budget projection (Rs. 790–880) is not an amount billed. The id is account `BW-4471902`, not the mobile number. | Yes: 420 − 420 + 747.90 + 134.62 = **882.52** |
| 04_scanned_water_INR | image-only, skewed, low-res, "DUPLICATE" watermark | Needs OCR. **The skew moves the qty/rate and amount columns half a row** (without deskew, *Previous balance* lines up with *Payments received*). The watermark covers the amount due (`1,0?9.05`). The date `24-NOV-26` has a 2-digit year. `MM-I` vs `MM-1`. `SWG-30` has no qty. There is no tax. | Lines sum to 1018.30, and 540.75 − 500 + 1018.30 = 1059.05. It reconciles only if the obscured total reads that way. **Unreadable or low-confidence digit → null + review.** |
| 05_keyvalue_gas_CAD | key-value cards, FR/EN | Each card is one line ("Code GN-R1 · 182 m3 at 0.4650"). Two taxes (GST 7.12 + QST 14.21, each with a rate). **The bill does not add up:** 142.48 + 21.33 + 96.40 − 96.40 = **163.81**, but it prints **187.81** (off by 24.00). Keep 187.81 and flag it. | **No**: diff 24.00 |

These become the golden test files (§8). They are used **only to measure**, never as templates.

## 2. Goals and non-goals

**Goals**
- `docker compose up` on a clean clone, with no `.env` and no keys: Postgres starts, migrations run, every
  file in `samples/` is processed, rows land in the DB and `results/*.json` are written. No manual step.
- Every target column from the brief (§2.1), with its exact name. Money and quantities are `NUMERIC`.
  Python `Decimal` end to end.
- A confidence in [0,1] per field, computed from **independent signals**, with provenance (page, bbox, text span).
- Bill 05 comes out `is_arithmetic_valid=false`. Bill 04 is read correctly or flagged. No silent wrong value.
- Every model or OCR engine is behind an adapter. Hosted → local is an env-var change, shown in the README
  and the Loom.
- A React + TypeScript review UI: the document list, a page view with bbox overlays, confidence,
  reconciliation, and an upload for the live Round 2 test.
- Small commits with clear messages from the first one.

**Non-goals:** per-sample templates or rules keyed on provider names; auth; job-queue infra; cloud deploy;
model fine-tuning; correcting a bill's figures (we report, never fix); editing values in the UI.

### 2.1 Brief contract (restated)
- **document_headers**: `id`, `source_file`, `document_number` (as printed), `document_date` (ISO date, bill date),
  `issuer_name`, `issuer_id` (tax/company reg. id if printed), `recipient_name`, `recipient_id` (account/consumer no),
  `base_unit char(3)` (ISO 4217 of the amount due), `declared_total` (amount due as printed, with its sign),
  `adjustment_1`+`_unit` = **balance brought forward** (signed), `adjustment_2`+`_unit` = **payments received, stored
  negative**, `adjustment_3`+`_unit` = **any other amount billed or credited this cycle outside the lines**, in its
  printed currency; default 0 and `base_unit`. Projections, estimates, holds and usage are not billed amounts.
  `total_tax_amount` = taxes/levies added **outside** the lines, summed; default 0. `is_arithmetic_valid`,
  `needs_review`, `review_reasons`.
- **document_line_items** (subtotal rows are not lines): `header_id`, `line_number` (1..n, continuing across pages),
  `line_description` (full, wrapped, both languages), `classification_code` (as printed, else null),
  `quantity` (null if the line states none), `unit_of_measure` ∈ {KWH, KW, KL, M3, GB, MIN, SMS, MONTH, DAY, TRIP, EA}
  (null when qty is null), `uom_as_printed`, `unit_value` (every printed decimal), `line_total` (credits negative).
- **Reconciliation:** valid when `Σ line_total + adj1 + adj2 + total_tax_amount (+ adj3) = declared_total`, counting
  a component only if it is in the base currency and part of the amount due. Tolerance = one minor unit.
  Also check qty × rate vs line_total. An unreadable figure → null, `needs_review=true`, `is_arithmetic_valid=false`.
- **Rules:** store what is printed; null over a guess.
- **Result JSON**: `{"document": "<stem>", "header": {...all header columns except flags...}, "line_items": [{...}],
  "is_arithmetic_valid": bool, "needs_review": bool, "review_reasons": [str], "confidence": {...}}`. Numbers are
  plain decimal strings, dates `YYYY-MM-DD`, missing values `null` (keys are never omitted). We add
  `"reconciliation"` and `"provenance"` as extra top-level keys.
  `header` holds exactly the brief header columns except `id` and the three flags, plus `billing_period_start`,
  `billing_period_end`, `due_date`. `confidence` and `provenance` share their keys: `"header.<column>"` and
  `"line_items[<line_number>].<column>"`; `confidence[k]` is a decimal string, `provenance[k] = {page, bbox, text_span, extractor}`.
  `field_confidence.field_name` uses the same keys.

## 3. Constraints
- Stack: Python or TypeScript, PostgreSQL in Docker. No paid key required. A hosted key is optional and
  read from env. `.env.example` has no values. Gitleaks runs as a pre-commit hook.
- On-premise target: no AGPL dependencies (so **no PyMuPDF**), CPU-only by default.
- Time: about 1.5 days if the deadline is 7 Dec, 3.5 days if it is 9 Dec.

## 4. What exists today
An empty folder (`.codebase/` index only). Local tools: Docker 29, Python 3.14 (the container pins
3.12), Node 24, Ollama, gitleaks. The Codex CLI is out of quota until 23 Dec.

## 5. Options considered

### 5.1 Language / stack
| Option | Pros | Cons |
|---|---|---|
| **A. Python 3.12 + FastAPI** | Best PDF/OCR/CV ecosystem. `Decimal` in the stdlib. Pydantic gives validation + JSON Schema for LLM structured output | A second language next to React |
| B. TypeScript + NestJS | One language | Weak OCR/layout tooling (tesseract.js, pdf.js word boxes). Decimal needs a library |

**Chosen: A.** Most of the work is document processing. Frontend: **React 18 + TypeScript + Vite +
TanStack Query + Tailwind**, served by nginx. TS types are generated from FastAPI's `/openapi.json`
(`openapi-typescript`).

### 5.2 Extraction approach
| Option | How | Pros | Cons |
|---|---|---|---|
| A. Rules only | layout heuristics + regex | Free, deterministic, no keys | Brittle on unseen layouts |
| B. LLM only | text/image → JSON | Robust to layout | Needs a model on a clean clone. Can hallucinate or shift decimals. No provenance |
| **C. Hybrid "propose, then verify"** | words + bboxes → extractors propose **values as printed with line references** (heuristic always; LLM when reachable) → a deterministic verifier grounds, normalises, reconciles and scores | Works with no keys. More robust when an LLM is available. Every number is tied to printed words, so hallucinations and shifted decimals are caught | More moving parts |

**Chosen: C.** The model never decides a value on its own. Anything it returns that is not printed
becomes null + review, and the arithmetic cross-checks catch a dropped decimal.

### 5.3 Components
| Concern | Choice | Rejected |
|---|---|---|
| PDF words + bboxes | **pdfplumber** (MIT) | PyMuPDF (AGPL); Docling (torch, multi-GB image; named as the upgrade path) |
| PDF → image | **pypdfium2** | pdf2image (poppler) |
| OCR | **Tesseract 5** (5.5) via pytesseract TSV, two passes (psm 4 on a contrast-stretched copy, psm 6 on the deskewed gray) merged by per-word confidence, Debian packages `tesseract-ocr tesseract-ocr-eng tesseract-ocr-deu tesseract-ocr-fra`, behind `OcrEngine` | PaddleOCR / docTR (heavier; they plug into the same adapter). RapidOCR (PaddleOCR models on ONNX) is not the primary reader (it glues words and gives one score per line), but since 2026-12-06 it **cross-checks** Tesseract: a reading both engines produce is trusted, a number they disagree on is null (`OCR_SECOND_ENGINE`, default `rapidocr`) |
| Image cleanup | **OpenCV headless** | none |
| Local LLM | **Ollama**, default `qwen2.5:3b` (CPU-friendly), with `qwen2.5:7b-instruct` as an option, `num_ctx=8192` | none |
| Hosted / other LLM | **OpenAI-compatible adapter** (OpenAI, Groq, OpenRouter, Gemini's OpenAI endpoint, local vLLM / LM Studio: only `base_url` differs) | one SDK per vendor |
| DB | SQLAlchemy 2 + psycopg 3 + **Alembic** | raw SQL |
| Dates | `dateutil` with a custom `parserinfo` holding EN/DE/FR month names | `dateparser` (heavy, too lenient) |
| Deps | `pip` + `pyproject.toml`, `requires-python = ">=3.12,<3.13"`, base image `python:3.12-slim` | Alpine (musl breaks the opencv and pdfium wheels) |

## 6. Design

### 6.1 Runtime (`docker-compose.yml`)
```
db           postgres:16, healthcheck pg_isready, volume pgdata, host port ${DB_PORT:-5433} (avoids clashing with a local Postgres)
api          FastAPI. Entrypoint: `alembic upgrade head` → start uvicorn on :8000 immediately →
             a background task processes SAMPLES_DIR (per-file try/except; a failure → processing_runs.status=failed).
             /api/health reports {db, providers, ingest: {total, done, failed, running}}.
             Mounts: ./samples:/app/samples:ro  ./results:/app/results  uploads volume:/app/uploads
             Runs as root in the container (so the ./results bind mount is writable on any host OS).
web          multi-stage: node build → nginx on :5173, proxies /api → api:8000
             (client_max_body_size 25m, proxy_read_timeout 180s)
ollama       profile "llm": ollama/ollama with a healthcheck (`ollama list`)
             Volumes: pgdata, uploads, cache.
ollama-init  profile "llm": one-shot `ollama pull ${OLLAMA_MODEL}`, depends_on ollama healthy
```
- Every compose variable uses `${VAR:-default}`, so a clean clone needs **no `.env`**.
- `docker compose up` → db, api, web. Extraction = heuristic + Tesseract, no network model.
- `LLM_PROVIDERS=ollama docker compose --profile llm up` → the api's ingest task first **waits for the
  provider's health probe** (up to `PROVIDER_STARTUP_WAIT_S`, default 900 s, while the model pulls) before
  processing. During this startup wait a failed probe does not trip the cooldown. This is the "config change" demo.

### 6.2 Package layout (all new)
```
app/
  config.py            Settings (pydantic-settings) – every env var in §6.9
  db.py, models.py     engine/session, ORM for §6.4
  cli.py               `python -m app.cli process <path>... [--providers ...]`
  pipeline/run.py      process_file(path: Path, origin: Literal["samples","upload"]) -> DocumentResult
  pipeline/ingest.py   sha256, magic-byte type sniffing, size/page caps
  layout/types.py      Word, Line, PageLayout, DocLayout
  layout/pdf_text.py   pdfplumber → PageLayout (CropBox- and rotation-normalised)
  layout/quality.py    text-layer quality gate
  layout/ocr/preprocess.py, layout/ocr/tesseract_engine.py
  layout/lines.py      words → lines (y-overlap), column x-positions
  extractors/types.py  Candidate*, Extractor protocol
  extractors/heuristic/{header,table,cards,summary}.py + lexicon.yaml
  extractors/llm.py    prompt + JSON Schema, uses adapters
  adapters/{base,ollama,openai_compat,router}.py
  normalise/{numbers,dates,units,currency}.py
  verify/{grounding,merge,reconcile,score,review}.py
  money.py             ISO 4217 minor units
  output/json_writer.py
  api/{routes,schemas}.py
migrations/versions/0001_initial.py
tests/ (unit, golden/, fixtures/)    web/ (Vite)    samples/    results/    docs/
```

### 6.3 Core types (`layout/types.py`, `extractors/types.py`)
```python
Word(id: str "p{page}w{n}", page: int (1-based), text: str, bbox: tuple[float,float,float,float]  # x0,y0,x1,y1, 0–1, top-left origin, in the served page image's coordinates
     conf: float, source: Literal["text_layer","ocr"])
Line(id: str "p{page}l{n}", page: int, words: list[Word], text: str)
PageLayout(page: int, width_px: int, height_px: int, image_path: Path, words: list[Word], lines: list[Line], source: str, quality_flags: list[str])
DocLayout(pages: list[PageLayout], sha256: str, source_file: str)

Cited(value_as_printed: str | None, word_ids: list[str])          # every proposed value cites words
CandidateTax(label: Cited, rate: Cited, amount: Cited)
CandidateAmount(kind: Literal["previous_balance","payment","other_billed","informational","subtotal"],
                label: Cited, amount: Cited, currency: Cited, in_amount_due: bool | None)
CandidateLine(description: Cited, code: Cited, quantity: Cited, uom: Cited, rate: Cited, total: Cited)
CandidateDocument(extractor: str, header: dict[str, Cited], lines: list[CandidateLine],
                  taxes: list[CandidateTax], amounts: list[CandidateAmount], declared_total: Cited)

class Extractor(Protocol):
    name: str
    def extract(self, doc: DocLayout) -> CandidateDocument: ...
```
`Cited.word_ids` always holds word ids. `LlmExtractor` receives `line_ids` from the model and resolves them to word ids
during grounding (the matched run of words on those lines). `CandidateDocument.header` keys: `document_number,
document_date, issuer_name, issuer_id, recipient_name, recipient_id, currency, billing_period_start, billing_period_end, due_date`.
A bill sent to the LLM page by page is combined like this: lines concatenated in page order; for each header key, the first non-null
value; amounts and taxes concatenated, de-duplicated by (kind, normalised amount).

`DocumentResult` (Pydantic, `app/output/schema.py`) *is* the result JSON, and `api/schemas.py` reuses it.

**Lists first, mapping later.** Extractors return taxes and amounts as lists. `verify/` maps them to the
brief's columns: `adjustment_1` = Σ previous_balance, `adjustment_2` = Σ payment (forced negative),
`adjustment_3` = Σ other_billed (if they mix currencies, keep the base-currency sum + the reason
`adjustment_3_multi_currency`), `total_tax_amount` = **Σ tax amounts computed by us from the grounded
components** (this is how 05's 21.33 is derived; a printed "Total taxes" line is used only as a check).

### 6.4 Data model (Alembic `0001_initial`)
All money/qty columns are `NUMERIC` (no fixed scale, so every printed decimal is kept). Times are `timestamptz default now()`.
- `document_headers`: `id uuid pk default gen_random_uuid()`, `source_file text not null`,
  `file_sha256 text not null unique`, the brief columns from §2.1 (`char(3)` units, `review_reasons jsonb not null
  default '[]'`, `total_tax_amount numeric` **nullable**, no DB default; the app writes 0 when the bill shows no
  tax and null when a tax is printed but unreadable), plus `origin text` (samples/upload), `storage_path text`,
  `result_path text`, `billing_period_start date`, `billing_period_end date`, `due_date date`,
  `adjustment_3_in_amount_due bool`, `reconciliation jsonb`, `extractors_used text[]`, `created_at`.
  Index on `source_file`.
- `document_line_items`: `id bigserial pk`, `header_id uuid fk on delete cascade`, the brief columns,
  `line_total numeric` (nullable: an unreadable OCR amount is stored null + `unreadable:line_total`, which forces review and
  `is_arithmetic_valid=false`), `unit_of_measure text check (unit_of_measure in (KWH,KW,KL,M3,GB,MIN,SMS,MONTH,DAY,TRIP,EA))`,
  `unique(header_id, line_number)`. No constraint ties qty to unit (an unknown unit is legal and gets flagged).
- **Nullability:** every brief column except `source_file` is nullable (null over a guess); the `*_unit` columns are `char(3)` and nullable.
- `field_confidence`: `id bigserial`, `header_id uuid fk on delete cascade`, `line_item_id bigint null fk on delete cascade`,
  `field_name text` (`header.declared_total`, `line.unit_value`, …), `value_text text`, `confidence numeric(4,3)`,
  `page int`, `bbox jsonb`, `text_span text`, `extractor text`, `signals jsonb`. Index on `header_id`.
- `processing_runs`: `id uuid`, `source_file`, `file_sha256`, `origin text`, `storage_path text`, `status text check in (started, layout_done, extracted, done, failed)`,
  `providers_tried jsonb default '[]'`, `error text`, `started_at`, `finished_at`. Layout output is cached on
  disk at `CACHE_DIR/<sha256>/layout.json`, with page images at `CACHE_DIR/<sha256>/page-<n>.png` (on a named
  volume `cache`), so a retry skips OCR.

**Identity:** a document is its `file_sha256`. Re-processing the same bytes replaces that header and its
children in one transaction. Samples write `results/<stem>.json` (the brief's names). Uploads keep a
sanitised name (`Path(name).name`, allowlist `[A-Za-z0-9._-]`), are stored at `/app/uploads/<sha256>.<ext>`
and write `results/uploads/<stem>_<sha8>.json`, so they never overwrite a sample's result.

### 6.5 Pipeline (`pipeline/run.py: process_file`)
1. **Ingest:** sha256, magic-byte sniff (PDF/PNG/JPEG/TIFF, anything else → failed run), caps: 25 MB,
   20 pages, `Image.MAX_IMAGE_PIXELS = 50e6`.
2. **Layout:** every page is rendered with pypdfium2 to a PNG (used by the UI and by OCR).
   - The text-layer gate, **per page**, runs when the page has fewer than 20 chars or more than 30 %
     `(cid:` / non-printable chars → OCR. Optional `LAYOUT_VERIFY_TEXT_LAYER`: OCR the page as well; if the
     word-set Jaccard overlap is < 0.6 → `text_layer_mismatch`, and the page uses OCR.
   - OCR preprocessing: resize **by pixel width** (to about 2500 px; downscale above 4000 px); grayscale;
     deskew estimated on text-sized connected components only, **clamped to ±15°**, using projection-profile
     variance (ignores the diagonal watermark); light-gray suppression with an adaptive (Sauvola) threshold.
     We run 2 OCR passes (deskewed raw + suppressed) and keep, per word position, the token with the higher
     conf. The **deskewed image** is saved as the page image, so the bboxes match what the UI shows.
3. **Extract:** `HeuristicExtractor` always runs. If `LLM_PROVIDERS` is non-empty, `ProviderRouter`
   picks the first healthy provider and `LlmExtractor` runs once (§6.6).
   - Heuristic, generic (no provider names), driven by `lexicon.yaml`:
     ```yaml
     # each key: list of lowercase, accent-folded regexes matched against a line's text
     header: {document_number: [...], document_date: [...], recipient_id: [...], issuer_id: [gstin, ust-idnr, neq, vat, ...], ...}
     columns: {description: [...], code: [...], quantity: [qty, menge, quantite], unit: [...], rate: [rate, preis, prix], amount: [...]}
     amounts: {previous_balance: [...], payment: [...], subtotal_running: [carried forward, brought forward, uebertrag, report],
               subtotal: [current charges, zwischensumme, sous-total], declared_total: [amount due, zu zahlen, montant du, total due],
               tax: [gst, vat, mwst, tps, tvq, qst, levy, tax, cess*], informational: [projected, estimate, usage, budget plan, invoiced separately, not part of]}
     ```
     (`cess*` counts as a tax only in the summary block; inside a table it is a line.)
     - Header: a label regex on a line → the value is the rest of the line or the next aligned token. The issuer name is the
       largest-font or first line on page 1 (text layer) or the first line (OCR).
     - Table: a header line with ≥ 3 column labels sets the column x-ranges. A row is a line with a money token in the amount
       column. A line with no amount token whose text falls inside the description column is merged into the previous row
       (wrapped text). Works across pages, and line numbers continue across them.
     - Cards (no table header found): split the words into blocks by whitespace gaps (> 2 × median line height); a
       block with a title + `qty unit at|@|x rate` and/or a `Code X` token + an amount → one line.
     - Summary: label → amount pairs outside the line table, classified by the lexicon into `CandidateAmount`/`CandidateTax`.
       A foreign-currency amount, or one whose line or next line matches `informational` → `in_amount_due=false`.
   - LLM: the prompt sends numbered lines with a coarse x-position per word group, e.g.
     `p1l12 [x.05] Grundpreis / Base fee [x.58] GP-S [x.70] 3 Monat [x.80] 11,9000 [x.92] 35,70`.
     The JSON Schema mirrors `CandidateDocument`, but `Cited.word_ids` is replaced by `line_ids`. The model must
     copy text, never compute. A bill longer than about 6 k tokens is sent one page at a time and the results are concatenated.
4. **Ground + normalise:**
   - Grounding: `value_as_printed` must equal (after whitespace/case folding) a contiguous run of words on the cited
     lines/words. In numeric tokens only, `O→0, I/l→1, S→5` are allowed and mark the match `fuzzy`. No match →
     null + `ungrounded:<field>`. Provenance = the union bbox of the matched words.
   - **OCR number safety:** a money or quantity token from OCR whose min char/word conf is < `OCR_MIN_NUMERIC_CONF`
     (default 70), or that fails strict grouping (`^\(?-?\d{1,3}([,.]\d{3})*([.,]\d+)?\)?$`, so `1,09.05` is
     rejected), → null + `unreadable:<field>`. A misread digit therefore becomes a flagged null.
   - Numbers (`normalise/numbers.py`): the document locale is decided by votes: `\d+,\d{2}\b` and `\d{1,3}(\.\d{3})+,\d+`
     → EU; `\d+\.\d{2}\b` and `\d{1,3}(,\d{3})+\.\d+` → EN. Then priors: currency EUR / DE-FR labels add +1 EU.
     A token like `1.287` is read under the winning locale; with a tie it gets `parse=0.7` and the reason `ambiguous_number_locale`.
     4-decimal rates (`0,0450`) are never thousands groups (the decimal part ≠ 3 digits, or the token sits in the rate column).
     `(x)`, a trailing `-` or `CR` → negative.
   - Dates: ISO first, then day-first with EN/DE/FR month tables. US `MM/DD` is accepted only when day > 12 makes
     it unambiguous; otherwise day-first + `parse=0.7`. A 2-digit year → `parse=0.7`.
   - Units: map table (§2.1 codes; Monat/mois → MONTH, Tag/jour → DAY, Stk/each → EA, m³ → M3). An unknown unit →
     `unit_of_measure=null` + `unknown_unit:<printed>`.
   - Currency: an explicit ISO code or a `Currency/Währung/Devise` label > a symbol (`Rs.`/`₹`/`INR`, `€`). A bare `$` →
     `base_unit=null` + review. The arithmetic still runs, treating the document as single-currency.
   - Payments are forced negative. If the printed value was positive → `payment_sign_inferred`.
5. **Merge** (only when 2 extractors ran): lines are aligned by description similarity (token Jaccard ≥ 0.5) in document
   order; an unmatched line from either side is kept and gets `line_only_in:<extractor>`. For each field: same normalised
   value → agreement. Different values → keep the one that passes **more local checks**, computed per candidate before
   step 6 by the same functions in `verify/reconcile.py` (for a line field: its qty × rate check; for a header money field:
   the main rule evaluated with each candidate's value), then the one with the higher `source × grounding`, then the LLM on non-table layouts / the heuristic on
   table layouts. The field gets `extractor_disagreement:<field>` and `corroboration=0.5`.
6. **Reconcile** (`Decimal`, `tol = 10**-minor_units(base_unit)`):
   - Main rule from §2.1. Absent on the bill (no previous-balance label at all) → 0. Printed but unreadable → null →
     `is_arithmetic_valid=false`.
   - Line checks: `|qty × rate − line_total| ≤ tol` (no re-rounding, so half-up and banker's both pass).
   - Running-subtotal checkpoints (only `subtotal_running` rows and the single `subtotal`/current-charges row): the running sum must match the printed figure.
   - Tax checks per tax line with a printed rate: `|taxable_base × rate − amount| ≤ tol`, where taxable_base = Σ lines.
   - **`is_arithmetic_valid` = main rule passes AND no figure in it is null.** A failed line, checkpoint or tax check
     does not change it, but it adds a reason and sets `needs_review`. All checks go into `reconciliation` jsonb
     (`components`, `expected_total`, `declared_total`, `diff`, `checks[]`). We may print the computed `expected_total`
     there; it is **never** written to `declared_total`.
7. **Score** (§6.7) and **review**: `needs_review = review_reasons non-empty OR any required field < REVIEW_THRESHOLD (0.80)`.
   Required fields: `document_number, document_date, issuer_name, recipient_id, base_unit, declared_total`, and every line's
   `line_total`. Other fields are scored and shown, but a low score only adds the reason `low_confidence:<field>`.
8. **Persist** in one transaction, then **write the JSON** atomically (temp file + `os.replace`). Run status → `done`.

### 6.6 Adapters and provider rotation (`app/adapters/`)
```python
class LlmProvider(Protocol):
    name: str
    def health(self) -> bool: ...                                   # 3 s timeout
    def extract_json(self, system: str, user: str, schema: dict, timeout_s: float) -> dict: ...
class OcrEngine(Protocol):
    def read(self, image: np.ndarray, langs: str) -> list[Word]: ...
```
- `OllamaProvider`: `POST /api/chat` with `format=<schema>` and `options.num_ctx=8192`. Health = `GET /api/tags` lists `OLLAMA_MODEL`.
- `OpenAICompatProvider`: `POST {base}/chat/completions` with `response_format={"type":"json_schema",...}`. On a 400 it retries
  once with `json_object`. The response is validated with Pydantic either way. Health = `GET {base}/models`.
- `ProviderRouter(order: list[str]).run(task: Callable[[LlmProvider], T]) -> tuple[str, T]` calls `task` on each available
  provider in turn. `LlmExtractor` raises `SchemaInvalid` after Pydantic validation fails, and the router counts it.
  `providers_tried` entries look like `{name, ok, error, ms}`.
- `ProviderRouter`: a provider is **unavailable** if its health probe fails, or after
  401/402/403/429/5xx, a timeout, or 2 schema-invalid replies. It is then skipped for `PROVIDER_COOLDOWN_S` (300) and
  the next one is tried. Every attempt is appended to `processing_runs.providers_tried`.
- **Half-processed documents:** the layout is cached on disk by sha256, and nothing is written to the result
  tables before step 8. A provider failure mid-document → the next provider is tried from step 3. If every
  provider fails, the document is finished with the heuristic only + `llm_unavailable`. If the process dies,
  the run stays `started/layout_done/extracted`, and the next start re-runs any non-`done` run for files that
  still exist.

### 6.7 Confidence (computed, not self-reported)
`confidence = source × parse × grounding × corroboration`
- **source**: text layer 1.0; OCR = min word conf / 100 over the field's words.
- **parse**: 1.0 clean; 0.7 for ambiguous locale / 2-digit year / ambiguous date order; 0 fails → null.
- **grounding**: exact 1.0; fuzzy 0.8; ungrounded → null (no score).
- **corroboration**: 1.0 if an arithmetic check covering the field passes **or** two extractors agree; 0.85 if nothing
  covers it; 0.5 if a covering check fails or the extractors disagree.

Consequence (intended): an OCR field with conf 0.93 and no covering check scores 0.79, so it goes to review. Scanned
bills get reviewed unless the arithmetic corroborates them. The README includes a **calibration table** from the
golden set (accuracy of fields scored ≥ 0.8 vs < 0.8). A wrong value can only score high if it is printed **and**
satisfies the arithmetic.

### 6.8 API (`app/api/`) and frontend (`web/`)
- `GET /api/health` → `{db: bool, providers: {name: bool}, ingest: {...}}`
- `GET /api/documents` → `[{id, source_file, origin, base_unit, declared_total, is_arithmetic_valid, needs_review, reason_count, status}]`,
  including failed runs (taken from `processing_runs`, with `id=null`, `status="failed"`, `error`).
- `GET /api/documents/{id}` → the result JSON (§2.1) + `field_confidence[]` + `pages: [{n, width_px, height_px}]`.
- `GET /api/documents/{id}/pages/{n}.png` (n is 1-based) → the stored page image the bboxes refer to.
- `POST /api/documents` (multipart `file`) → 201 + the result, synchronous (≤ 180 s). 413 for oversize, 415 for an unknown type.
- `POST /api/documents/{id}/reprocess` → reuses the stored file and the layout cache.
- UI: `DocumentsPage` (table, badges, upload dropzone) and `DocumentPage` (the page image with bbox overlays
  coloured by confidence; tabs for Header, Lines and Reconciliation; review reasons; clicking a field highlights its box).

### 6.9 Config (names and defaults; `.env.example` lists the names with no values)
`DATABASE_URL` (compose default `postgresql+psycopg://bills:bills@db:5432/bills`, local-only credentials) ·
`SAMPLES_DIR=/app/samples` · `RESULTS_DIR=/app/results` · `UPLOADS_DIR=/app/uploads` · `CACHE_DIR=/app/cache` ·
`PROCESS_ON_START=true` · `REVIEW_THRESHOLD=0.80` · `OCR_ENGINE=tesseract` · `OCR_LANGS=eng+deu+fra` ·
`OCR_MIN_NUMERIC_CONF=70` · `LAYOUT_VERIFY_TEXT_LAYER=false` · `LLM_PROVIDERS=` (empty = heuristic only; e.g.
`ollama` or `openai_compat,ollama`) · `OLLAMA_BASE_URL=http://ollama:11434` · `OLLAMA_MODEL=qwen2.5:3b` ·
`OPENAI_COMPAT_BASE_URL=` · `OPENAI_COMPAT_API_KEY=` (secret, never defaulted) · `OPENAI_COMPAT_MODEL=` ·
`PROVIDER_TIMEOUT_S=120` · `PROVIDER_COOLDOWN_S=300` · `PROVIDER_STARTUP_WAIT_S=900`.

## 7. Implementation plan
| # | Phase | Main files | Done when |
|---|---|---|---|
| 0 | Skeleton (2 h) | `pyproject.toml`, `Dockerfile`, `docker-compose.yml`, `.env.example`, `.gitignore`, `.pre-commit-config.yaml`, `app/{config,db,models}.py`, `migrations/versions/0001_initial.py`, `samples/*`. `git init` + push | `docker compose up` creates the tables, `/api/health` is up |
| 1 | Text-layer path (5 h) | `pipeline/*`, `layout/{types,pdf_text,lines,quality}.py`, `extractors/heuristic/*`, `lexicon.yaml`, `normalise/*`, `output/json_writer.py` | JSON + DB rows for 01, 02, 03, 05 |
| 2 | Verify (3 h) | `verify/*`, `money.py` | 05 flagged; 01/02/03 valid |
| 3 | OCR (4 h) | `layout/ocr/*` | 04 extracted, or its fields flagged unreadable |
| 4 | Tests + README (3 h) | `tests/*`, `README.md` | `pytest` passes (known failures marked `xfail` with a reason); **submittable slice, 7 Dec night** |
| 5 | LLM adapter (4 h) | `adapters/*`, `extractors/llm.py`, `verify/merge.py`, compose `llm` profile | Switching by env var demonstrated |
| 6 | Frontend (5 h) | `web/`, `api/*` (the API can start in phase 4), nginx | 5 docs with overlays + upload |
| 7 | Clean-clone run + Loom (2 h) | README cost/latency section | Fresh clone works end to end |

If time is short, the frontend (6) is cut before the LLM adapter (5): the LLM is what helps on unseen
layouts at Round 2. Simplifications we accept: no job queue, synchronous upload, a single worker.
Commit after every logical step (about 25-40 commits). Budget: about 28 h of work, so 7 Dec is only
possible for phases 0-4.

## 8. Testing and rollout
- Unit (`tests/unit/`): numbers (`1.287` EU/EN, `1,287.00`, `(45.00)`, `402,19`, `12.40-`, `0,0450`, `1,09.05` rejected),
  dates (`24.11.2026`, `24-NOV-26`, `2026-11-25`, `3. Dezember 2026`, `5 déc. 2026`), units, minor units, reconcile
  (76.365 vs 76.37 passes; 05-style 24.00 diff fails; absent vs unreadable tax), grounding (a hallucinated `403.19` → null),
  a shifted decimal (`481.851` fails a checkpoint), tax summing, router fallback (fake providers: 429 → next; all down → `llm_unavailable`).
- 04's golden expects `declared_total` = `1059.05` **or** null; null passes only if `unreadable:declared_total` is in the reasons.
  Any other value fails the test (a silent misread).
- Golden (`tests/golden/<stem>.json`, the brief's JSON shape, written **by hand from the printed bills**): field-by-field
  comparison producing the README results table. Hard asserts: 05 `is_arithmetic_valid == false`; no line item is a
  subtotal; no invented codes (the expected value null must stay null).
- Generalisation: `tests/fixtures/make_synthetic.py` (reportlab) builds 2 new layouts (different column order;
  USD with a bare `$` + an ISO label; one bill that does not add up), run in the tests.
- DB: an integration test against the compose Postgres (`docker compose run api pytest -m integration`).
- Before submitting: `git clone` into a temp dir → `docker compose up` → diff `results/` against the committed
  files; `gitleaks detect` over the whole history.

## 9. Risks and open questions
- The heuristic misses an unseen layout at Round 2 → the LLM profile on the laptop, plus the disagreement and grounding flags.
- Tesseract cannot read 04's watermarked total → 2-pass OCR. Otherwise null + `unreadable:declared_total`. Never filled from the arithmetic.
- The Ollama pull is slow → outside the default path; the 3b model is the default.
- **Open → Aditya:** (1) the deadline, 7 or 9 Dec? (2) Is 03's USD roaming `adjustment_3` (excluded)? (3) Is 04's `BOARD ID`
  an `issuer_id`? (default: yes, plus the reason `issuer_id_label_uncertain`, which sends the bill to review; no ad-hoc score cap) (4) Store a
  payment printed positive as negative? (default: yes, with a reason).
- **Known limitations (from the phase-1 code review, not fixed yet):** amounts in 0-decimal currencies (JPY/KRW)
  are not recognised as money; a credit marked by a separate `CR` word or a trailing currency symbol (`45.00€`)
  is read as positive / unreadable; locale voting counts every number on the page (section numbers, times);
  the table parser assumes qty | unit | rate order when a unit word is present; a centred Description header
  can miss left-aligned rows; a label glued to its value (`Date:24-Nov-2026`) or an id printed with spaces
  (`DE 123 456`) is not read; card titles that wrap over two lines keep only the first line.
- **Open → Digvijay:** is there a hosted key for demos (e.g. a free Groq/Gemini tier), or Ollama only?

## 10. Review log (Goldfish)
Codex was out of quota (until 23 Dec), so all passes ran on the **Antigravity CLI** (`agy`, Gemini), read-only, in parallel on v1 of this doc.

| Pass | Finding | Decision |
|---|---|---|
| Comprehension | Understood the problem, the hybrid design and the flow correctly. Gaps: the brief's contract wasn't in the doc, the adjustment meanings, conflicting module paths, the header heuristics, merge tie-breaks, the meaning of "required fields", the Ollama startup race | Accepted: added §2.1, §6.2, §6.3, header rules, the merge order, the required list, `ollama-init` + the startup wait |
| Antagonistic | Blocker: 05's tax is a sum, so "quote, don't compute" would null it | **Accepted**: taxes/amounts are lists, summed by the verifier (§6.3) |
| Antagonistic | Blocker: an OCR misread digit passes grounding | **Accepted**: `OCR_MIN_NUMERIC_CONF` + strict grouping → null (§6.5.4) |
| Antagonistic | Blocker: uploads have no storage; source_file/stem collisions; path traversal | Accepted: sha256 identity, uploads volume, sanitised names, `results/uploads/` |
| Antagonistic | Blocker: `field_confidence` FK without cascade | Accepted |
| Antagonistic | Blocker: ingest before uvicorn starts | Accepted: serve first, ingest in the background, per-file try/except |
| Antagonistic | Blocker: Ollama pull race trips the breaker | Accepted: `ollama-init` + `PROVIDER_STARTUP_WAIT_S` |
| Antagonistic | Major: compose without defaults, Alpine wheels, tesseract langs, results permissions | Accepted: `${VAR:-}`, `python:3.12-slim`, explicit packages, root in container |
| Antagonistic | Major: nginx body/timeout, upload caps | Accepted |
| Antagonistic | Major: dateutil has no DE/FR months | Accepted: custom `parserinfo` |
| Antagonistic | Major: deskew locks onto the watermark; overlay misalignment; DPI-based upscaling; suppression erases ink | Accepted: ±15° clamp on text components, serve the deskewed image, pixel-width resize, Sauvola + 2-pass OCR |
| Antagonistic | Major: locale voting ignores single-separator tokens | Accepted |
| Antagonistic | Major: tax `default 0` conflates absent and unreadable | Accepted: nullable column, the app decides 0 vs null. (The brief says "default 0", which we apply in the app for the absent case) |
| Antagonistic | Major: one OpenAI-compat class for Ollama; num_ctx; no x-positions | Accepted: a separate Ollama provider, `num_ctx=8192`, `json_object` fallback, x-positions in the prompt |
| Antagonistic | Major: merge tie-break / cap contradiction; OCR fields always under threshold | Accepted the tie-break order + a single 0.5 rule. The threshold effect is **kept on purpose** (scans get reviewed unless corroborated) |
| Antagonistic | Major: sample-specific assumptions (adj3, wrapped lines, subtotal checkpoints, per-tax rates, 7B on CPU) | Accepted: lists before mapping, wrapped-line merge by the missing amount, restricted checkpoints, per-tax checks, 3b default |
| Antagonistic | Minor: bare `$` | Partly: keep `base_unit=null` + review (no guessing CAD from tax names, per "null over a guess"), but run the arithmetic as single-currency |
| Antagonistic | Minor: scope too big; drop the layout cache/breaker, CHAR(3), handwritten TS | Partly: cache moved to disk, the separate `migrate` service dropped, TS types generated. **Rejected:** dropping CHAR(3) (the brief fixes the type) and dropping rotation (the brief asks how unavailability is decided) |
| Antagonistic | Minor: Python 3.14 host vs 3.12 | Accepted: pinned, tests run in Docker |
| Readiness r1 | **NO-GO**: brief contract missing, types/signatures, DDL detail, JSON shape, env defaults, lexicon schema, page/bbox contract, tests | Accepted: added §2.1, §6.3, the §6.4 DDL, §6.9 defaults, the lexicon schema, the bbox convention, the §8 cases |
| Readiness r2 | **NO-GO** (8 items): `line_total not null` vs OCR null; brief-column nullability; `processing_runs.origin`; JSON key spec; `Cited` line vs word ids; merge needing checks before reconcile; router signature + multi-page combine; the 0.6 cap outside the formula; cache volume; 04 golden rule | Accepted all: nullable `line_total`, a nullability rule, origin/storage_path, JSON key spec, word-id resolution, local checks in merge, the router signature, the page combine, cap → reason, the cache volume, the 04 golden rule. The remaining open items are the questions for Aditya in §9 (they have defaults). Max rounds reached. |
| Code review, phase 1 | Antigravity | 12 findings on `app/` + `tests/` | Accepted and fixed: grounding by equality (not substring) + all word ids must exist; amounts/taxes grounded; adjustment_3 null on unreadable/mixed currency; base currency resolved before summary classification (re-run) and ISO-frequency moved to last resort; date part of one word; balanced brackets; Indian grouping; YYYY/MM/DD and `Nov 24, 26`; table description limit with code left of description; units never taken as codes; header carried across pages; first header that yields rows; headings not merged into wrapped descriptions; label/amount pairs within one line; bounded look-ahead for "not part of"; next-segment fallback blocked by its own label; `bank account` excluded; numeric-only right side rejects a column split; failed ingest leaves a run. Deferred: the items under "Known limitations" in §9. |
| Code review, phase 2 | Antigravity | 10 findings on reconcile / review / score / date evidence | All accepted and fixed: zero extracted lines can never reconcile; a balance or payment left out for currency is a reason; base_unit null still runs the sum single-currency (as §6.5 says); foreign or out-of-range checkpoints are skipped with a reason; day/month evidence ignores 2-digit-year tokens and an inferred month-first order is a reason; ambiguous locale lowers adjustment_3 / tax confidence; mixed included/excluded adjustment_3 is a reason; a bare `$` on a summary amount is a reason; the printed tax total is grounded. Corroboration rule refined: a field covered by both passing and failing checks scores 0.75 (e.g. 05's lines whose qty x rate holds while the total does not). |
| Code review, phases 3-4 | Antigravity | 10 findings on OCR, assembler, table, summary, eval | Accepted: a repeated separator needs 3-digit groups (`1.059.05` no longer reads as 105905); OCR merge never emits a word twice and prefers confident split readings; tax rate grounded and OCR-safe; uncorroborated OCR fields default to 0.80 corroboration (always reviewed); unknown-unit reason names the field; summary fallback runs after projection filtering and skips dates; unlabelled header columns typed quantity-first and leftovers dropped; a numbered row never ends the table; `report` anchored; EXIF rotation for photos; eval compares ids as text, flags extra lines and a false "valid" only on their own evidence. Deviation recorded: the watermark-suppressed image is not used for OCR (it erased the sample's text, measured). Not done: multi-page TIFF input. |
| Code review, phases 5-6 | Antigravity | 10 findings on adapters, router, LLM extractor, merge, API, UI | All accepted: malformed model output becomes `SchemaInvalid` and rotates (router also catches anything else); unreadable values are never "agreement"; adjustment_3 merged; only line-level disagreements can be downgraded by passing arithmetic; lines aligned by description; extractor agreement never lifts an OCR field; upload runs in a worker thread, refuses to overwrite a sample, removes the file on failure, nginx 26m; reprocess checks the stored file and keeps the document id; health status is read-only (no cooldown while a model loads) and the router is thread-safe; grounded page-2 values beat ungrounded page-1 ones; an ungrounded currency makes its amount unusable; "JSON" in the prompt for json_object mode; provider errors drop the httpx request (no key in tracebacks). |
| Clean-clone run | | `gh repo clone` into an empty folder, no `.env`, `docker compose up --build` | Containers healthy, ingest 5/5, regenerated `results/` byte-identical to the committed files, 105 tests pass in the fresh image, UI on :8088 |
| Deviations | | | UI port 8088 (5173 clashes with local dev servers); plain CSS instead of Tailwind and hand-written TS types instead of openapi-typescript (fewer build steps). |
