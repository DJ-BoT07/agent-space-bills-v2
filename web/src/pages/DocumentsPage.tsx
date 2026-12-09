import { useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bot, ChevronRight, CircleAlert, CircleCheck, CircleX, Download, FileText, Search, Trash2, Upload } from "lucide-react";
import { api, downloadJson } from "../api";
import { useDelete, useUpload } from "../hooks";
import type { DocumentSummary } from "../types";

export type Filter = "all" | "review" | "valid" | "failed";

const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "review", label: "Needs review" },
  { key: "valid", label: "Reconciled" },
  { key: "failed", label: "Failed" },
];

function matches(d: DocumentSummary, f: Filter) {
  if (f === "failed") return !d.id;
  if (!d.id) return false;
  if (f === "review") return d.needs_review;
  if (f === "valid") return !!d.is_arithmetic_valid;
  return true;
}

function initials(name?: string | null) {
  return (name ?? "?").replace(/[^A-Za-zÀ-ÿ ]/g, "").split(" ").filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
}

const go = (f: Filter) => (window.location.hash = f === "all" ? "#/bills" : `#/bills?f=${f}`);

function Row({ d }: { d: DocumentSummary }) {
  const remove = useDelete();
  if (!d.id) {
    return (
      <tr className="row-failed">
        <td><div className="cell-doc"><span className="avatar bad">!</span><div><strong className="mono">{d.source_file}</strong><span className="error">{d.error ?? `processing stopped at '${d.status}'`}</span></div></div></td>
        <td colSpan={6}><span className="chip bad"><CircleX size={12} /> Failed</span></td>
        <td />
      </tr>
    );
  }
  const usedModel = (d.extractors_used ?? []).some((e) => e.startsWith("llm:"));
  return (
    <tr className="clickable" onClick={() => (window.location.hash = `#/doc/${d.id}`)}>
      <td>
        <div className="cell-doc">
          <span className="avatar">{initials(d.issuer_name)}</span>
          <div>
            <strong>{d.issuer_name ?? <span className="null">provider not read</span>}</strong>
            <span className="mono">{d.source_file}</span>
          </div>
        </div>
      </td>
      <td className="mono">{d.document_number ?? <span className="null">null</span>}</td>
      <td className="mono">{d.document_date ?? <span className="null">null</span>}</td>
      <td className="num mono strong">
        {d.declared_total != null ? <>{d.declared_total} <span className="muted">{d.base_unit ?? ""}</span></> : <span className="null">not readable</span>}
      </td>
      <td className="num">{d.line_count ?? 0}</td>
      <td>
        {d.is_arithmetic_valid
          ? <span className="chip good"><CircleCheck size={12} /> Reconciles</span>
          : <span className="chip bad"><CircleX size={12} /> Doesn't add up</span>}
      </td>
      <td>
        {d.needs_review
          ? <span className="chip warn" title={d.first_reason ?? undefined}><CircleAlert size={12} /> {d.reason_count} {d.reason_count === 1 ? "reason" : "reasons"}</span>
          : <span className="chip neutral">None</span>}
        {usedModel && <span className="ai-chip" title="Checked by the AI model"><Bot size={10} /> AI</span>}
      </td>
      <td className="num row-actions">
        {d.origin === "upload" && (
          <button className="icon-btn danger" title="Delete this uploaded bill" disabled={remove.isPending}
                  onClick={(e) => { e.stopPropagation(); remove.ask(d.id!, d.source_file); }}>
            <Trash2 size={14} />
          </button>
        )}
        <ChevronRight size={15} className="muted" />
      </td>
    </tr>
  );
}

export default function DocumentsPage({ filter }: { filter: Filter }) {
  const docs = useQuery({ queryKey: ["documents"], queryFn: api.documents, refetchInterval: 5000 });
  const upload = useUpload();
  const input = useRef<HTMLInputElement>(null);
  const [q, setQ] = useState("");
  const [currency, setCurrency] = useState("all");
  const [sort, setSort] = useState("name");
  const [uploadsOnly, setUploadsOnly] = useState(false);
  const [dragging, setDragging] = useState(false);

  const all = docs.data ?? [];
  const read = all.filter((d) => d.id);
  const currencies = useMemo(() => [...new Set(all.map((d) => d.base_unit).filter(Boolean))] as string[], [all]);
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const list = all.filter((d) =>
      matches(d, filter)
      && (currency === "all" || d.base_unit === currency)
      && (!uploadsOnly || d.origin === "upload")
      && (!needle || [d.source_file, d.issuer_name, d.document_number, d.recipient_name].some((v) => v?.toLowerCase().includes(needle))));
    return [...list].sort((a, b) =>
      sort === "amount" ? Number(b.declared_total ?? 0) - Number(a.declared_total ?? 0)
        : sort === "review" ? b.reason_count - a.reason_count
          : sort === "date" ? (b.document_date ?? "").localeCompare(a.document_date ?? "")
            : a.source_file.localeCompare(b.source_file));
  }, [all, filter, q, currency, sort, uploadsOnly]);

  const count = (f: Filter) => all.filter((d) => matches(d, f)).length;
  const kpis = [
    { label: "Bills processed", value: read.length, tone: "" },
    { label: "Reconcile", value: count("valid"), tone: "good", of: read.length },
    { label: "Need review", value: count("review"), tone: "warn", of: read.length },
    { label: "Failed", value: count("failed"), tone: count("failed") ? "bad" : "" },
    { label: "Charge lines read", value: read.reduce((n, d) => n + (d.line_count ?? 0), 0), tone: "" },
  ];

  return (
    <section
      className="main"
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => { e.preventDefault(); setDragging(false); e.dataTransfer.files[0] && upload.mutate(e.dataTransfer.files[0]); }}
    >
      <header className="page-head">
        <div>
          <h1>Bills</h1>
          <p>Every bill the service has read, with its arithmetic verdict and what needs a person.</p>
        </div>
        <div className="page-actions">
          <button className="btn-ghost" onClick={() => downloadJson("bills.json", shown)}><Download size={14} /> Export</button>
          <input ref={input} type="file" accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff" hidden
            onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])} />
          <button className="btn-primary inline" onClick={() => input.current?.click()} disabled={upload.isPending}>
            <Upload size={14} /> {upload.isPending ? "Processing…" : "Upload bill"}
          </button>
        </div>
      </header>

      <div className="kpis">
        {kpis.map((k) => (
          <div className="kpi" key={k.label}>
            <span className="kpi-label">{k.label}</span>
            <strong className={k.tone}>{docs.data ? k.value : "–"}</strong>
            {k.of !== undefined && docs.data && (
              <div className={`bar ${k.tone}`}><div style={{ width: `${k.of ? (100 * k.value) / k.of : 0}%` }} /></div>
            )}
          </div>
        ))}
      </div>

      <div className="toolbar">
        <div className="segmented" role="tablist" aria-label="Filter bills">
          {FILTERS.map((f) => (
            <button key={f.key} role="tab" aria-selected={filter === f.key} className={filter === f.key ? "active" : ""} onClick={() => go(f.key)}>
              {f.label} <span className="count">{count(f.key)}</span>
            </button>
          ))}
        </div>
        <span className="spacer" />
        <label className="search">
          <Search size={14} />
          <input placeholder="Search provider, bill no., customer…" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <select className="pill" value={currency} onChange={(e) => setCurrency(e.target.value)} aria-label="Currency">
          <option value="all">All currencies</option>
          {currencies.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="pill" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort">
          <option value="name">Sort: file name</option>
          <option value="date">Sort: bill date</option>
          <option value="amount">Sort: amount due</option>
          <option value="review">Sort: most reasons</option>
        </select>
        <label className="check"><input type="checkbox" checked={uploadsOnly} onChange={(e) => setUploadsOnly(e.target.checked)} /> Uploads only</label>
      </div>

      {(dragging || upload.isPending) && (
        <div className="drop-hint"><Upload size={14} /> {upload.isPending ? "Processing the bill… progress is shown at the bottom right." : "Drop the bill to process it"}</div>
      )}
      {upload.isError && <p className="error">{(upload.error as Error).message}</p>}
      {docs.isError && <p className="error">{(docs.error as Error).message}</p>}

      <div className="table-wrap">
        <table className="table bills">
          <thead>
            <tr>
              <th>Provider · file</th><th>Bill no.</th><th>Bill date</th><th className="num">Amount due</th>
              <th className="num">Lines</th><th>Arithmetic</th><th>Review</th><th />
            </tr>
          </thead>
          <tbody>
            {shown.map((d) => <Row key={d.id ?? d.source_file} d={d} />)}
            {docs.isLoading && <tr><td colSpan={8} className="muted">Loading…</td></tr>}
          </tbody>
        </table>
        {docs.data && shown.length === 0 && (
          <div className="empty">
            <FileText size={22} />
            <strong>No bills here</strong>
            <span>Drop a PDF or image anywhere on this page, or use Upload bill.</span>
          </div>
        )}
      </div>
      <p className="foot-note muted small">{shown.length} of {all.length} shown · drag a file anywhere on this page to upload it</p>
    </section>
  );
}
