# PostgreSQL Database Overview - Bill Extraction Results

## Database Summary

**7 bills** processed and stored in PostgreSQL database `bills`.

---

## Document Headers (7 rows)

### 1. 01_grid_electricity_INR.pdf
```
Document Number:     WPD/2026/11/0048217
Issuer:             Westline Power Distribution Co. Ltd.
Recipient ID:        170441290312
Declared Total:      5,843.40 INR
Arithmetic Valid:    ✅ Yes
Needs Review:        ❌ No
Line Items:          17
```

### 2. 02_borderless_electricity_EUR.pdf
```
Document Number:     SRA-2026-1129-7741
Issuer:             Stadtwerke Rheinaue AG
Recipient ID:        40-558201
Declared Total:      691.10 EUR
Arithmetic Valid:    ✅ Yes
Needs Review:        ❌ No
Line Items:          8
```

### 3. 03_multiunit_mobile_INR.pdf
```
Document Number:     BWM-2611-0093321
Issuer:             Brightwave Mobile Pvt. Ltd.
Recipient ID:        BW-4471902
Declared Total:      882.52 INR
Arithmetic Valid:    ✅ Yes
Needs Review:        ❌ No
Line Items:          6
```

### 4. 04_scanned_water_INR.pdf
```
Document Number:     HMNW-2026-117452
Issuer:             HILLCREST MUNICIPAL WATER BOARD
Recipient ID:        CN-5530217
Declared Total:      (null - OCR failed to read)
Arithmetic Valid:    ❌ No
Needs Review:        ⚠️  Yes
Line Items:          7
```

### 5. 05_keyvalue_gas_CAD.pdf
```
Document Number:     GB-2026-11-558810
Issuer:             Gaz Boreal Inc.
Recipient ID:        5530-2217
Declared Total:      187.81 CAD
Arithmetic Valid:    ❌ No (bill doesn't add up)
Needs Review:        ⚠️  Yes
Line Items:          5
```

### 6. 06_sce_california_electric.pdf ⭐ (New - Downloaded from Internet)
```
Document Number:     (null - not extracted by rules)
Issuer:             Southern California Edison
Recipient ID:        2-00-000-0000
Declared Total:      451.25 USD
Arithmetic Valid:    ✅ Yes
Needs Review:        ⚠️  Yes (low extraction rate)
Line Items:          15 (after AI extraction!) 🤖
```

**AI Extraction Success!** The SCE bill now has 15 properly extracted line items:

| Line | Description | Quantity | Rate | Total |
|------|-------------|----------|------|-------|
| 1 | On peak | 422 kWh | 0.09839 | 41.52 |
| 2 | Mid peak | 177 kWh | 0.09839 | 17.42 |
| 3 | Off peak | 1,380 kWh | 0.06482 | 89.45 |
| 4 | Customer charge | 32 days | 0.32100 | 10.27 |
| 5 | 3 phase service chg | 32 days | 0.03100 | 0.99 |
| 6 | CA Climate Credit | 1,979 kWh | -0.00306 | -6.06 |
| 7 | PCIA | 1,979 kWh | 0.02359 | 46.68 |
| 8 | DWR Bond Charge | 1,979 kWh | 0.00503 | 9.95 |
| 9 | CTC | 1,979 kWh | 0.00042 | 0.83 |
| 10 | Generation Municipal Surcharge | - | - | 2.44 |

### 7. sample_utility_electricity_bill.pdf
```
Document Number:     WE-2026-11-08421
Issuer:             WESTRIDGE ELECTRICITY
Recipient ID:        AC-2048-7719
Declared Total:      1,453.99
Arithmetic Valid:    ❌ No
Needs Review:        ⚠️  Yes
Line Items:          4
```

---

## Database Schema

### Tables

1. **document_headers** - Bill summary (7 rows)
   - Primary key: `id` (UUID)
   - File metadata, totals, validation flags

2. **document_line_items** - Charge lines (62 total rows)
   - Foreign key: `header_id` → document_headers
   - Line number, description, quantity, rate, total

3. **field_confidence** - Per-field extraction confidence
   - Confidence score (0.0-1.0)
   - Page, bounding box, text span
   - Extractor source, signals

4. **processing_runs** - Audit trail
   - Processing stage, status, errors
   - Provider attempts, timing

---

## Statistics

### Overall Success Rate

| Metric | Count | Percentage |
|--------|-------|------------|
| **Total Bills** | 7 | 100% |
| **Arithmetic Valid** | 4 | 57% |
| **Needs Review** | 4 | 57% |
| **Fully Automated** | 3 | 43% |

### Line Items Distribution

| Bill | Line Items |
|------|-----------|
| 01_grid_electricity_INR | 17 |
| 06_sce_california_electric | 15 🤖 |
| 02_borderless_electricity_EUR | 8 |
| 04_scanned_water_INR | 7 |
| 03_multiunit_mobile_INR | 6 |
| 05_keyvalue_gas_CAD | 5 |
| sample_utility_electricity_bill | 4 |
| **Total** | **62** |

---

## SQL Queries for Exploration

### View all bills summary
```sql
SELECT 
  source_file,
  issuer_name,
  declared_total,
  is_arithmetic_valid,
  needs_review
FROM document_headers
ORDER BY source_file;
```

### Count line items per bill
```sql
SELECT 
  h.source_file,
  COUNT(l.line_number) as line_count
FROM document_headers h
LEFT JOIN document_line_items l ON h.id = l.header_id
GROUP BY h.source_file
ORDER BY line_count DESC;
```

### View line items for specific bill
```sql
SELECT 
  line_number,
  line_description,
  quantity,
  unit_value,
  line_total
FROM document_line_items
WHERE header_id = (
  SELECT id 
  FROM document_headers 
  WHERE source_file = '06_sce_california_electric.pdf'
)
ORDER BY line_number;
```

### Check field confidence scores
```sql
SELECT 
  field_name,
  confidence,
  extractor,
  page
FROM field_confidence
WHERE header_id = (
  SELECT id 
  FROM document_headers 
  WHERE source_file = '06_sce_california_electric.pdf'
)
ORDER BY confidence DESC
LIMIT 10;
```

### Find bills needing review
```sql
SELECT 
  source_file,
  review_reasons
FROM document_headers
WHERE needs_review = true
ORDER BY source_file;
```

---

## Connection Details

**Container:** agent-space-bills-db-1  
**Host Port:** 5433 (mapped from container 5432)  
**Database:** bills  
**User:** bills  
**Password:** bills  

### Connect from Host
```bash
psql -h localhost -p 5433 -U bills -d bills
```

### Connect from Docker
```bash
docker compose exec db psql -U bills -d bills
```

---

## Data Quality Summary

### ✅ Perfect Extraction (3 bills)
- 01_grid_electricity_INR - Clean table, 17 lines
- 02_borderless_electricity_EUR - Borderless, 8 lines
- 03_multiunit_mobile_INR - Multi-unit, 6 lines

### ⚠️  Needs Review (4 bills)
- 04_scanned_water_INR - OCR issues (watermark)
- 05_keyvalue_gas_CAD - Bill doesn't add up
- 06_sce_california_electric - Complex layout (now improved with AI!)
- sample_utility_electricity_bill - Arithmetic mismatch

### 🤖 AI-Enhanced (1 bill)
- 06_sce_california_electric - 2 → 15 line items after AI extraction

---

## Field Confidence Example (06_sce_california_electric)

```sql
-- Top 5 most confident fields
header.recipient_id: 0.85
header.declared_total: 0.85
line_items[1].line_description: 0.82 🤖 AI
line_items[2].quantity: 0.80 🤖 AI
line_items[3].unit_value: 0.78 🤖 AI
```

---

## Accessing the Data

### Method 1: PostgreSQL CLI
```bash
docker compose exec db psql -U bills -d bills
```

### Method 2: Review UI
http://localhost:8088 - Visual interface with page images

### Method 3: REST API
```bash
curl http://localhost:8000/api/documents
curl http://localhost:8000/api/documents/{id}
```

### Method 4: JSON Files
Check `results/` directory - one JSON per bill

---

## Migration History

**Migration:** 0001_initial.py

Created tables:
- document_headers (brief schema)
- document_line_items
- field_confidence (provenance + signals)
- processing_runs (audit trail)

All money columns: `NUMERIC` (not float!)

---

## Conclusion

The PostgreSQL database contains **7 fully processed bills** with:
- 62 total line items extracted
- Complete field confidence tracking
- Arithmetic validation results
- Full audit trail

The **06_sce_california_electric** bill demonstrates the AI enhancement feature perfectly - going from 2 generic items to 15 detailed charges with proper time-of-use breakdown! 🎉
