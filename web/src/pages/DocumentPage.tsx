import React, { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Check, ChevronLeft, CircleAlert, CircleCheck, CircleX, Copy, Download, Info, Layers, RefreshCw, Trash2 } from "lucide-react";
import { api, downloadJson } from "../api";
import { useDelete } from "../hooks";
import type { DocumentDetail, FieldRow, OcrWord } from "../types";
import { Explanation, ModelDrawer, ModelView } from "./ModelPanels";
import { OcrView, wordOutcome } from "./OcrPanel";

const THRESHOLD = 0.8;
type Tab = "header" | "lines" | "checks" | "ocr" | "reasons" | "model" | "json";

function level(conf: number): "good" | "warn" | "bad" {
  return conf >= THRESHOLD ? "good" : conf >= 0.5 ? "warn" : "bad";
}

function Value({ v }: { v: string | number | null | undefined }) {
  return v === null || v === undefined || v === "" ? <span className="null">null</span> : <span className="mono">{v}</span>;
}

function Conf({ f, isModelField }: { f?: FieldRow; isModelField?: boolean }) {
  if (!f) return <span className="muted small">default</span>;
  const c = Number(f.confidence);
  const isFromModel = f.extractor === "model" || isModelField;
  return (
    <span className="conf-cell">
      {isFromModel && <span className="ai-chip" title="Found by the AI model"><Bot size={10} /> AI</span>}
      <span className={`conf ${level(c)}`} title={Object.entries(f.signals).map(([k, v]) => `${k} ${v}`).join(" × ")}>
        {c.toFixed(2)}
      </span>
    </span>
  );
}

const HEADER_ROWS: [string, string][] = [
  ["document_number", "Bill number"],
  ["document_date", "Bill date"],
  ["issuer_name", "Provider"],
  ["issuer_id", "Provider tax / reg. id"],
  ["recipient_name", "Customer"],
  ["recipient_id", "Account / consumer no."],
  ["base_unit", "Currency"],
  ["billing_period_start", "Period start"],
  ["billing_period_end", "Period end"],
  ["due_date", "Due date"],
  ["adjustment_1", "Previous balance (adj. 1)"],
  ["adjustment_2", "Payments (adj. 2)"],
  ["adjustment_3", "Other amount (adj. 3)"],
  ["total_tax_amount", "Taxes outside lines"],
  ["declared_total", "Amount due (as printed)"],
];

/** "header.declared_total" -> "Amount due (as printed)"; "line_items[3].line_total" -> "line 3 total" */
function fieldLabel(key: string): string {
  const h = HEADER_ROWS.find(([col]) => `header.${col}` === key);
  if (h) return h[1];
  const m = key.match(/^line_items\[(\d+)\]\.(.*)$/);
  return m ? `line ${m[1]} ${m[2].replace(/^line_/, "").replace(/_/g, " ")}` : key;
}

function PageViewer({ doc, selected, onSelect, words, selectedWord, onSelectWord }: {
  doc: DocumentDetail; selected: string | null; onSelect: (k: string) => void;
  words?: OcrWord[]; selectedWord?: string | null; onSelectWord?: (id: string) => void;  // the OCR tab's words
}) {
  const [page, setPage] = useState(1);
  const jumpTo = words?.find((w) => w.id === selectedWord)?.page;
  useEffect(() => { if (jumpTo) setPage(jumpTo); }, [jumpTo, selectedWord]);
  const boxes = words ? [] : doc.fields.filter((f) => f.page === page && f.bbox);
  const wordBoxes = (words ?? []).filter((w) => w.page === page);
  return (
    <div className="viewer">
      <div className="viewer-head">
        <Layers size={13} /> Page {page} of {doc.pages.length || 1} · {words ? `${wordBoxes.length} OCR words compared` : `${boxes.length} fields`}
        <span className="spacer" />
        {doc.pages.length > 1 && doc.pages.map((p) => (
          <button key={p.n} className={`page-btn ${p.n === page ? "active" : ""}`} onClick={() => setPage(p.n)} aria-label={`Page ${p.n}`}>
            {p.n}
          </button>
        ))}
      </div>
      <div className="page">
        <img src={api.pageUrl(doc.id, page)} alt={`page ${page}`} />
        {boxes.map((f) => {
          const [x0, y0, x1, y1] = f.bbox!;
          return (
            <div
              key={f.key}
              className={`box ${level(Number(f.confidence))} ${selected === f.key ? "selected" : ""}`}
              style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
              title={`${f.key} = ${f.value ?? "null"} (${f.confidence})`}
              onClick={() => onSelect(f.key)}
            />
          );
        })}
        {wordBoxes.map((w) => {
          const [x0, y0, x1, y1] = w.bbox;
          const o = wordOutcome(w);
          return (
            <div
              key={w.id}
              className={`box wbox ${o.tone} ${selectedWord === w.id ? "selected" : ""}`}
              style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
              title={`Tesseract ${w.tesseract.map((t) => `'${t.text}'`).join(" / ")} · RapidOCR ${w.rapidocr ? `'${w.rapidocr}'` : "no text"}`
                + `${w.model === null ? "" : ` · image model ${w.model ? `'${w.model}'` : "could not read"}`} → ${o.label}`}
              onClick={() => onSelectWord?.(w.id)}
            />
          );
        })}
      </div>
      {words && doc.ocr?.mode === "text_layer" ? (
        <div className="legend">
          <span><i style={{ background: "var(--good)" }} />matches PDF text</span>
          <span><i style={{ background: "var(--warn)" }} />differs from PDF text</span>
          <span><i style={{ background: "var(--bad)" }} />engines read differently</span>
        </div>
      ) : words ? (
        <div className="legend">
          <span><i style={{ background: "var(--good)" }} />engines agree</span>
          <span><i style={{ background: "var(--bad)" }} />read differently</span>
          <span><i style={{ background: "var(--ai, #8b5cf6)" }} />settled by image model</span>
          <span><i style={{ background: "var(--muted)" }} />Tesseract only</span>
        </div>
      ) : (
        <div className="legend">
          <span><i style={{ background: "var(--good)" }} />≥ 0.80</span>
          <span><i style={{ background: "var(--warn)" }} />≥ 0.50</span>
          <span><i style={{ background: "var(--bad)" }} />below</span>
          <span>click a box or a row to link them</span>
        </div>
      )}
    </div>
  );
}

// The API adds these to the result file for the UI (word boxes, page sizes, the row id);
// the JSON tab shows the file as written to results/, without them.
const UI_ONLY = new Set(["id", "pages", "fields", "origin", "ocr"]);

const TOKEN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false)\b|\b(null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;

function JsonView({ doc }: { doc: DocumentDetail }) {
  const [copied, setCopied] = useState(false);
  const result = useMemo(
    () => Object.fromEntries(Object.entries(doc).filter(([k]) => !UI_ONLY.has(k))),
    [doc],
  );
  const text = useMemo(() => JSON.stringify(result, null, 2), [result]);
  const parts = useMemo(() => {
    const out: React.ReactNode[] = [];
    let last = 0;
    for (const m of text.matchAll(TOKEN)) {
      const i = m.index ?? 0;
      if (i > last) out.push(text.slice(last, i));
      const cls = m[1] ? (m[2] ? "j-key" : "j-str") : m[3] ? "j-bool" : m[4] ? "j-null" : "j-num";
      out.push(<span key={i} className={cls}>{m[1] ?? m[0]}</span>);
      if (m[2]) out.push(m[2]);
      last = i + m[0].length;
    }
    out.push(text.slice(last));
    return out;
  }, [text]);
  const copy = () => navigator.clipboard?.writeText(text).then(() => {
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  });
  return (
    <>
      <div className="json-bar">
        <span className="muted small">results/{doc.document}.json</span>
        <span className="spacer" />
        <button className="pill" onClick={copy}>{copied ? <Check size={14} /> : <Copy size={14} />} {copied ? "Copied" : "Copy"}</button>
        <button className="pill" onClick={() => downloadJson(`${doc.document}.json`, result)}><Download size={14} /> Download</button>
      </div>
      <pre className="json-view mono">{parts}</pre>
    </>
  );
}

export default function DocumentPage({ id }: { id: string }) {
  const qc = useQueryClient();
  // An error is not final: the document may still be ingesting, or be reprocessed meanwhile.
  // Keep asking every few seconds while it fails, instead of caching the error.
  const q = useQuery({
    queryKey: ["document", id],
    queryFn: () => api.document(id),
    refetchInterval: (query) => (query.state.status === "error" ? 5000 : false),
  });
  const [tab, setTab] = useState<Tab>("header");
  const [selected, setSelected] = useState<string | null>(null);
  const [selectedWord, setSelectedWord] = useState<string | null>(null);
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30000 });
  // the model features (Check with model, the explanation, the Model tab) appear only when a
  // provider is actually there: Groq reachable with a valid key, or Ollama running with its model
  const hasModel = Object.values(health.data?.providers ?? {}).some(Boolean);
  const [drawer, setDrawer] = useState(false);
  const remove = useDelete(() => { window.location.hash = "#/bills"; });
  const reprocess = useMutation({
    mutationFn: () => api.reprocess(id),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["document"] });
      qc.invalidateQueries({ queryKey: ["documents"] });
      if (r.id && r.id !== id) window.location.hash = `#/doc/${r.id}`;
    },
  });
  const byKey = useMemo(() => Object.fromEntries((q.data?.fields ?? []).map((f) => [f.key, f])), [q.data]);
  const modelFilledFields = useMemo(() => new Set(q.data?.model_check?.filled_by_model ?? []), [q.data?.model_check?.filled_by_model]);

  if (q.isLoading || q.isError) {
    return (
      <section className="main">
        <a className="back" href="#/bills"><ChevronLeft size={15} /> Bills</a>
        {q.isError ? (
          <div className="state-box">
            <CircleAlert size={22} />
            <strong>{(q.error as Error).message}</strong>
            <span className="muted">The bill may still be processing. This page retries every few seconds.</span>
            <div className="row-gap">
              <button className="btn-ghost" onClick={() => q.refetch()} disabled={q.isFetching}>{q.isFetching ? "Retrying…" : "Retry"}</button>
              <button className="btn-primary inline" onClick={() => reprocess.mutate()} disabled={reprocess.isPending}>
                {reprocess.isPending ? "Reprocessing…" : "Reprocess"}
              </button>
            </div>
          </div>
        ) : <div className="state-box"><span className="spinner" /> <span className="muted">Loading the bill…</span></div>}
      </section>
    );
  }
  const doc = q.data!;
  const r = doc.reconciliation;
  const confident = doc.fields.filter((f) => Number(f.confidence) >= THRESHOLD).length;
  const pct = doc.fields.length ? Math.round((100 * confident) / doc.fields.length) : 0;
  const lowConfidence = pct < 50;  // suggest a second reading by the model
  const checksPassed = r ? r.checks.filter((c) => c.passed).length : 0;
  const rowClass = (key: string) => `clickable ${selected === key ? "selected" : ""}`;
  const header = doc.header as unknown as Record<string, string | null>;
  const diff = r?.diff != null ? Number(r.diff) : null;

  const TABS: { key: Tab; label: string; count: string }[] = [
    { key: "header", label: "Header", count: String(HEADER_ROWS.length) },
    { key: "lines", label: "Line items", count: String(doc.line_items.length) },
    { key: "checks", label: "Checks", count: r ? `${checksPassed}/${r.checks.length}` : "0" },
    { key: "ocr", label: "OCR engines", count: !doc.ocr ? "" : String(doc.ocr.mode === "text_layer"
        ? doc.ocr.pages.reduce((n, p) => n + (p.differ_text_layer ?? 0), 0)
        : doc.ocr.pages.reduce((n, p) => n + p.disagree, 0)) },
    { key: "reasons", label: "Review reasons", count: String(doc.review_reasons.length) },
    { key: "model", label: "AI model", count: doc.model_check?.provider ? "✓" : "" },
    { key: "json", label: "JSON", count: "" },
  ].filter((t) => t.key !== "model" || hasModel) as { key: Tab; label: string; count: string }[];
  const shown: Tab = tab === "model" && !hasModel ? "header" : tab;
  // on the OCR tab the page shows the compared words: the disputed ones and the selected field's
  const ocrWords = shown === "ocr" && doc.ocr
    ? doc.ocr.words.filter((w) => w.check === "disagree" || w.by?.startsWith("vision:") || w.model !== null
        || w.matches_text_layer === false || (selected != null && (doc.ocr!.fields[selected] ?? []).includes(w.id)))
    : undefined;

  return (
    <section className="main">
      <a className="back" href="#/bills"><ChevronLeft size={15} /> Bills</a>
      <header className="doc-head">
        <div className="doc-title">
          <h1 title={doc.source_file}>{doc.header.issuer_name ?? doc.document}</h1>
          <div className="doc-sub">
            <span className="mono">{doc.source_file}</span>
            {doc.header.document_number && <><span className="sep">·</span><span className="mono">{doc.header.document_number}</span></>}
            {doc.origin === "upload" && <span className="chip neutral">upload</span>}
          </div>
          <div className="doc-chips">
            {doc.is_arithmetic_valid
              ? <span className="chip good"><CircleCheck size={12} /> Reconciles</span>
              : <span className="chip bad"><CircleX size={12} /> Does not reconcile</span>}
            {doc.needs_review
              ? <button className="chip warn as-button" onClick={() => setTab("reasons")}><CircleAlert size={12} /> Needs review · {doc.review_reasons.length}</button>
              : <span className="chip good">No review needed</span>}
          </div>
        </div>
        <div className="page-actions">
          {hasModel && (
            <button className={`btn-primary inline${lowConfidence && !doc.model_check?.provider ? " attention" : ""}`} onClick={() => setDrawer(true)} disabled={drawer}
                    title="Read this bill with the AI model as well, and compare its reading with the rules">
              <Bot size={15} /> Check with AI model
            </button>
          )}
          <button className="btn-ghost" onClick={() => reprocess.mutate()} disabled={reprocess.isPending} title="Read the bill again with the rules">
            <RefreshCw size={14} className={reprocess.isPending ? "spin" : ""} /> {reprocess.isPending ? "Reprocessing…" : "Reprocess"}
          </button>
          <button className="btn-ghost" onClick={() => downloadJson(`${doc.document}.json`, doc)} title="Download the result with its field boxes">
            <Download size={14} /> Export
          </button>
          {doc.origin === "upload" && (
            <button className="btn-ghost danger" onClick={() => remove.ask(doc.id, doc.source_file)} disabled={remove.isPending}
                    title="Delete this uploaded bill, its results and page images">
              <Trash2 size={14} /> {remove.isPending ? "Deleting…" : "Delete"}
            </button>
          )}
        </div>
      </header>

      {hasModel && lowConfidence && !doc.model_check?.provider && (
        <div className="model-banner">
          <span className="model-banner-icon"><Bot size={20} /></span>
          <div className="model-banner-text">
            <strong>Only {pct}% of fields are confident (≥ 0.80)</strong>
            <span>The rules could not read much of this bill with confidence. A second reading by the AI model
              can confirm fields, flag the ones it reads differently, and add values the rules missed.</span>
          </div>
          <button className="btn-primary inline" onClick={() => setDrawer(true)} disabled={drawer}>
            <Bot size={15} /> Check with AI model
          </button>
        </div>
      )}

      <div className="kpis doc">
        <div className="kpi"><span className="kpi-label">Computed from components</span><strong className="mono"><Value v={r?.expected_total} /></strong></div>
        <div className="kpi"><span className="kpi-label">Amount due as printed</span><strong className="mono"><Value v={r?.declared_total} /></strong></div>
        <div className={`kpi ${diff ? "bad" : ""}`}>
          <span className="kpi-label">Difference</span>
          <strong className={`mono ${diff ? "bad" : diff === 0 ? "good" : ""}`}><Value v={r?.diff} /></strong>
        </div>
        <div className="kpi">
          <span className="kpi-label">Fields ≥ 0.80</span>
          <strong>{confident}<span className="muted">/{doc.fields.length}</span></strong>
          <div className={`bar ${pct >= 80 ? "good" : pct >= 50 ? "warn" : "bad"}`}><div style={{ width: `${pct}%` }} /></div>
        </div>
        <div className="kpi">
          <span className="kpi-label">Read by</span>
          <strong className="readers">
            {doc.extractors_used.map((e) => <span key={e} className={e.startsWith("llm:") ? "ai-chip" : "chip neutral"}>{e.startsWith("llm:") ? <><Bot size={10} /> {e.slice(4)}</> : "rules + OCR"}</span>)}
          </strong>
          {doc.model_check?.provider && doc.model_check.filled_by_model.length > 0 && (
            <span className="kpi-foot">{doc.model_check.filled_by_model.length} {doc.model_check.filled_by_model.length === 1 ? "value" : "values"} found by the AI model</span>
          )}
        </div>
      </div>

      <div className="detail">
        <PageViewer doc={doc} selected={selected} onSelect={setSelected}
                    words={ocrWords} selectedWord={selectedWord} onSelectWord={setSelectedWord} />
        <div className="detail-panel">
          <div className="tabs" role="tablist" aria-label="Bill sections">
            {TABS.map((t) => (
              <button key={t.key} role="tab" aria-selected={shown === t.key} className={shown === t.key ? "active" : ""} onClick={() => setTab(t.key)}>
                {t.label}{t.count && <span className="count">{t.count}</span>}
              </button>
            ))}
          </div>
          <div className="tab-body">
            {shown === "header" && (
              <table className="table">
                <tbody>
                  {HEADER_ROWS.map(([col, label]) => {
                    const key = `header.${col}`;
                    const unit = header[`${col}_unit`];
                    const isModelField = modelFilledFields.has(key);
                    return (
                      <tr key={col} className={`${rowClass(key)} ${isModelField ? "model-extracted" : ""}`} onClick={() => setSelected(key)}>
                        <td className="label">{label}</td>
                        <td><Value v={header[col]} /> {unit && <span className="muted small">{unit}</span>}</td>
                        <td className="num"><Conf f={byKey[key]} isModelField={isModelField} /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}

            {shown === "lines" && (
              <div className="table-scroll">
                <table className="table">
                  <thead>
                    <tr><th>#</th><th>Description</th><th>Code</th><th className="num">Qty</th><th>Unit</th><th className="num">Rate</th><th className="num">Total</th><th className="num">Conf.</th></tr>
                  </thead>
                  <tbody>
                    {doc.line_items.map((li) => {
                      const key = `line_items[${li.line_number}].line_total`;
                      const descKey = `line_items[${li.line_number}].line_description`;
                      const isModelField = modelFilledFields.has(key) || modelFilledFields.has(descKey);
                      return (
                        <tr key={li.line_number} className={`${rowClass(key)} ${isModelField ? "model-extracted" : ""}`} onClick={() => setSelected(key)}>
                          <td className="muted">{li.line_number}</td>
                          <td>{li.line_description ?? <span className="null">null</span>}</td>
                          <td><Value v={li.classification_code} /></td>
                          <td className="num"><Value v={li.quantity} /></td>
                          <td><Value v={li.unit_of_measure} />{li.uom_as_printed && <span className="muted small"> ({li.uom_as_printed})</span>}</td>
                          <td className="num"><Value v={li.unit_value} /></td>
                          <td className="num"><Value v={li.line_total} /></td>
                          <td className="num"><Conf f={byKey[key]} isModelField={isModelField} /></td>
                        </tr>
                      );
                    })}
                    {doc.line_items.length === 0 && <tr><td colSpan={8} className="muted">No line items were read.</td></tr>}
                  </tbody>
                </table>
              </div>
            )}

            {shown === "checks" && r && (
              <>
                <div className="section-title">Components of the amount due</div>
                <table className="table">
                  <thead><tr><th>Component</th><th className="num">Value</th><th>Unit</th><th>Counted</th></tr></thead>
                  <tbody>
                    {Object.entries(r.components).map(([name, c]) => (
                      <tr key={name}>
                        <td className="mono">{name}</td>
                        <td className="num"><Value v={c.value} /></td>
                        <td>{c.unit}</td>
                        <td>{c.counted ? <span className="chip good">counted</span> : <span className="muted">no{c.note ? ` · ${c.note}` : ""}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="section-title">Arithmetic checks <span className="muted">· tolerance {r.tolerance}</span></div>
                <table className="table">
                  <thead><tr><th>Check</th><th className="num">Expected</th><th className="num">Printed</th><th className="num">Diff</th><th /></tr></thead>
                  <tbody>
                    {r.checks.map((c) => (
                      <tr key={c.name}>
                        <td><span className="mono">{c.name}</span>{c.note && <div className="muted small">{c.note}</div>}</td>
                        <td className="num"><Value v={c.expected} /></td>
                        <td className="num"><Value v={c.actual} /></td>
                        <td className="num"><Value v={c.diff} /></td>
                        <td className="num"><span className={`chip ${c.passed ? "good" : "bad"}`}>{c.passed ? "pass" : "fail"}</span></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}

            {shown === "ocr" && (
              <OcrView docId={doc.id} ocr={doc.ocr} field={selected} fieldLabel={fieldLabel}
                       selectedWord={selectedWord} onSelectWord={setSelectedWord} />
            )}

            {shown === "model" && <ModelView mc={doc.model_check} />}

            {shown === "json" && <JsonView doc={doc} />}

            {shown === "reasons" && (doc.review_reasons.length > 0 || !doc.is_arithmetic_valid) && (
              <Explanation id={doc.id} hasModel={hasModel}
                           version={`${doc.review_reasons.join("|")}:${doc.is_arithmetic_valid}`} />
            )}
            {shown === "reasons" && (
              <ul className="reasons">
                {doc.review_reasons.length === 0 && <li className="note"><CircleCheck size={14} color="var(--good)" /> No review reasons: every field cleared 0.80 and the arithmetic checks pass.</li>}
                {doc.review_reasons.map((reason) => (
                  <li key={reason}><CircleAlert size={14} color="var(--warn)" /><span className="mono">{reason}</span></li>
                ))}
                {doc.notes.map((n) => (
                  <li key={n} className="note"><Info size={14} /> {n}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>
      <ModelDrawer id={doc.id} open={drawer} onClose={() => setDrawer(false)}
                   onDone={(newId) => { if (newId && newId !== doc.id) window.location.hash = `#/doc/${newId}`; }} />
    </section>
  );
}
