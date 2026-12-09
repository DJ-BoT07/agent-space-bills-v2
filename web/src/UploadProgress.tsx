import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, Loader2, X } from "lucide-react";
import { dismissUpload, useUploadState, type UploadState } from "./hooks";

const STEPS: { key: string; label: string }[] = [
  { key: "upload", label: "Upload" },
  { key: "file", label: "Check the file" },
  { key: "layout", label: "Read the pages" },
  { key: "extract", label: "Find the fields" },
  { key: "verify", label: "Check the arithmetic" },
  { key: "save", label: "Save" },
];
const UPLOAD_SHARE = 8;  // % of the bar for sending the bytes; the rest is the service's work

function size(bytes: number): string {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function overall(u: UploadState): number {
  if (u.status === "done") return 100;
  const sending = Math.round(u.sent * UPLOAD_SHARE);
  return u.server ? Math.max(sending, UPLOAD_SHARE + Math.round(u.server.percent * (100 - UPLOAD_SHARE) / 100)) : sending;
}

/** Which step is running: everything before it is done. */
function stepIndex(u: UploadState): number {
  if (u.status === "done") return STEPS.length;
  if (!u.server) return 0;
  return Math.max(1, STEPS.findIndex((s) => s.key === u.server!.stage));
}

function useSeconds(since: number, running: boolean): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [running]);
  return Math.max(0, Math.round((now - since) / 1000));
}

/** The upload in flight: how far it has got, step by step. One panel for every upload button. */
export default function UploadProgress() {
  const u = useUploadState();
  const running = !!u && (u.status === "uploading" || u.status === "processing");
  const seconds = useSeconds(u?.startedAt ?? Date.now(), running);
  if (!u) return null;
  const pct = overall(u);
  const at = stepIndex(u);
  const s = u.server;
  const now = u.status === "error" ? u.error
    : u.status === "done" ? "Done. Opening the bill…"
    : !s ? (u.sent < 1 ? `Uploading ${size(u.sent * u.size)} of ${size(u.size)}` : "Uploaded. Waiting for the service…")
    : s.detail ?? s.label;

  return (
    <div className={`upl ${u.status}`} role="status" aria-live="polite">
      <div className="upl-head">
        {u.status === "error" ? <CircleAlert size={16} className="upl-ic bad" />
          : u.status === "done" ? <CircleCheck size={16} className="upl-ic good" />
          : <Loader2 size={16} className="spin upl-ic" />}
        <div className="upl-title">
          <strong title={u.name}>{u.name}</strong>
          <span>{size(u.size)} · {seconds}s</span>
        </div>
        <span className="upl-pct mono">{pct}%</span>
        {!running && <button className="icon-btn" onClick={dismissUpload} aria-label="Close"><X size={15} /></button>}
      </div>
      <div className="upl-bar" aria-hidden="true"><div style={{ width: `${pct}%` }} /></div>
      <p className="upl-now">{now}</p>
      <ol className="upl-steps">
        {STEPS.map((step, i) => {
          const state = u.status === "error" && i === at ? "failed" : i < at ? "done" : i === at ? "active" : "todo";
          const extra = step.key === "layout" && s?.stage === "layout" && s.pages ? ` · page ${s.page} of ${s.pages}`
            : step.key === "upload" && i === at ? ` · ${Math.round(u.sent * 100)}%` : "";
          return <li key={step.key} className={state}><i />{step.label}{extra}</li>;
        })}
      </ol>
      {running && <p className="upl-note">A scanned page takes about 10–15 s to read (two OCR engines); a PDF with a text layer, a second or two.</p>}
    </div>
  );
}
