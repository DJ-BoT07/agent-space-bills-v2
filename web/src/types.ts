// Mirrors app/output/schema.py (DocumentResult) and app/api/routes.py responses.

export type Decimal = string; // money and quantities travel as plain decimal strings

export interface DocumentSummary {
  id: string | null; // null for a run that never produced a document
  source_file: string;
  origin: string;
  status: string;
  error?: string | null;
  document_number?: string | null;
  issuer_name?: string | null;
  recipient_name?: string | null;
  document_date?: string | null;
  line_count?: number;
  first_reason?: string | null;
  base_unit?: string | null;
  declared_total?: Decimal | null;
  is_arithmetic_valid?: boolean;
  needs_review: boolean;
  reason_count: number;
  extractors_used?: string[];
}

export interface Header {
  document_number: string | null;
  document_date: string | null;
  issuer_name: string | null;
  issuer_id: string | null;
  recipient_name: string | null;
  recipient_id: string | null;
  base_unit: string | null;
  declared_total: Decimal | null;
  adjustment_1: Decimal | null;
  adjustment_1_unit: string | null;
  adjustment_2: Decimal | null;
  adjustment_2_unit: string | null;
  adjustment_3: Decimal | null;
  adjustment_3_unit: string | null;
  total_tax_amount: Decimal | null;
  billing_period_start: string | null;
  billing_period_end: string | null;
  due_date: string | null;
}

export interface LineItem {
  line_number: number;
  line_description: string | null;
  classification_code: string | null;
  quantity: Decimal | null;
  unit_of_measure: string | null;
  uom_as_printed: string | null;
  unit_value: Decimal | null;
  line_total: Decimal | null;
}

export interface Check {
  name: string;
  passed: boolean;
  expected: Decimal | null;
  actual: Decimal | null;
  diff: Decimal | null;
  note: string | null;
}

export interface Reconciliation {
  is_valid: boolean;
  tolerance: Decimal;
  components: Record<string, { value: Decimal | null; unit: string | null; counted: boolean; note?: string }>;
  expected_total: Decimal | null;
  declared_total: Decimal | null;
  diff: Decimal | null;
  checks: Check[];
}

export interface FieldRow {
  key: string;
  value: string | null;
  confidence: Decimal;
  page: number | null;
  bbox: [number, number, number, number] | null; // 0-1, top-left origin
  text_span: string | null;
  extractor: string | null;
  signals: Record<string, number>;
}

export interface ModelAttempt {
  name: string;
  ok: boolean;
  error: string | null;
  ms: number;
}

/** What the model did when a person asked for it on this bill. */
export interface ModelCheck {
  provider: string | null;
  ms: number | null;
  agreed: string[];
  disagreed: string[];
  filled_by_model: string[];
  differences?: { field: string; rules: string; model: string }[];
  notes?: string[];
  attempts: ModelAttempt[];
  /** Disputed OCR words shown to the image-reading model, and how many it settled. */
  ocr_words?: { asked: number; settled: number; no_match: number; unread: number } | null;
}

/** The model's plain-language explanation of a bill's review reasons. */
export interface Explanation {
  markdown: string;
  provider: string | null;
  ms: number;
  created_at: string | null;
}

export interface DocumentDetail {
  id: string;
  origin?: string;
  document: string;
  source_file: string;
  header: Header;
  line_items: LineItem[];
  is_arithmetic_valid: boolean;
  needs_review: boolean;
  review_reasons: string[];
  notes: string[];
  reconciliation: Reconciliation | null;
  extractors_used: string[];
  model_check?: ModelCheck | null;
  pages: { n: number; width_px: number; height_px: number }[];
  fields: FieldRow[];
}
