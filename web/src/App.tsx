import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, AlertTriangle, ArrowLeft, Bot, CheckCircle2, LayoutList, ShieldCheck, Upload, XCircle } from "lucide-react";
import { api } from "./api";
import { useUpload } from "./hooks";
import { Logo } from "./landing/parts";
import DocumentsPage, { type Filter } from "./pages/DocumentsPage";
import DocumentPage from "./pages/DocumentPage";
import LandingPage from "./pages/LandingPage";
import UploadProgress from "./UploadProgress";

// Hash routing keeps the static build servable by any web server: #/ (landing), #/bills?f=review, #/doc/<id>.
function useRoute(): string {
  const [hash, setHash] = useState(window.location.hash || "#/");
  useEffect(() => {
    const onChange = () => setHash(window.location.hash || "#/");
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash;
}

const NAV: { filter: Filter; label: string; icon: JSX.Element }[] = [
  { filter: "all", label: "All bills", icon: <LayoutList size={15} /> },
  { filter: "review", label: "Needs review", icon: <AlertTriangle size={15} /> },
  { filter: "valid", label: "Reconciled", icon: <CheckCircle2 size={15} /> },
  { filter: "failed", label: "Failed", icon: <XCircle size={15} /> },
];

/** What is reading bills right now: the rules always, plus any model that answers its health check. */
function StatusCard() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15000 });
  const h = health.data;
  const ing = h?.ingest;
  const providers = Object.entries(h?.providers ?? {});
  const pct = ing && ing.total ? Math.round((100 * ing.done) / ing.total) : 0;
  return (
    <div className="status-card">
      <div className="status-row">
        <span className={`dot ${h ? (h.db ? "good" : "bad") : "idle"}`} />
        <span>{!h ? "Connecting…" : h.db ? "Service online" : "Database unreachable"}</span>
      </div>
      <div className="status-row sub"><ShieldCheck size={13} /> Rules + OCR</div>
      {providers.map(([name, up]) => (
        <div key={name} className="status-row sub" title={up ? "answers its health check" : "not available"}>
          <Bot size={13} /> {name} <span className={`dot sm ${up ? "good" : "idle"}`} />
        </div>
      ))}
      {ing && ing.total > 0 && (
        <div className="status-ingest">
          <div className="status-ingest-top">
            <span>{ing.running ? `Reading ${ing.current ?? "…"}` : "Samples processed"}</span>
            <span className="mono">{ing.done}/{ing.total}</span>
          </div>
          <div className="bar"><div style={{ width: `${pct}%` }} /></div>
          {ing.failed > 0 && <span className="error small">{ing.failed} failed</span>}
        </div>
      )}
      <a className="status-link" href="/api/health" target="_blank" rel="noreferrer"><Activity size={12} /> Service health</a>
    </div>
  );
}

function Sidebar({ active }: { active: Filter | null }) {
  const docs = useQuery({ queryKey: ["documents"], queryFn: api.documents, refetchInterval: 5000 });
  const upload = useUpload();
  const input = useRef<HTMLInputElement>(null);
  const list = docs.data ?? [];
  const counts: Record<Filter, number> = {
    all: list.filter((d) => d.id).length,
    review: list.filter((d) => d.id && d.needs_review).length,
    valid: list.filter((d) => d.id && d.is_arithmetic_valid).length,
    failed: list.filter((d) => !d.id).length,
  };
  return (
    <aside className="sidebar">
      <a className="brand" href="#/" title="Agent Space home">
        <Logo size={24} />
        <span>Agent Space</span>
      </a>
      <input ref={input} type="file" accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff" hidden
        onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])} />
      <button className="btn-primary" onClick={() => input.current?.click()} disabled={upload.isPending}>
        <Upload size={15} /> {upload.isPending ? "Processing…" : "Upload bill"}
      </button>
      {upload.isError && <div className="error small">{(upload.error as Error).message}</div>}
      <div className="nav-label">Bills</div>
      <nav className="nav">
        {NAV.map((n) => (
          <a key={n.filter} href={n.filter === "all" ? "#/bills" : `#/bills?f=${n.filter}`} className={active === n.filter ? "active" : ""}>
            {n.icon}
            {n.label}
            <span className="count">{counts[n.filter]}</span>
          </a>
        ))}
      </nav>
      <div className="sidebar-foot">
        <StatusCard />
        <a className="back-site" href="#/"><ArrowLeft size={13} /> Back to site</a>
      </div>
    </aside>
  );
}

export default function App() {
  const route = useRoute();
  const doc = route.match(/^#\/doc\/([0-9a-f-]+)/);
  if (!doc && !route.startsWith("#/bills")) return <><LandingPage /><UploadProgress /></>;
  const f = (new URLSearchParams(route.split("?")[1] ?? "").get("f") as Filter | null) ?? "all";
  const filter: Filter = ["all", "review", "valid", "failed"].includes(f) ? f : "all";
  return (
    <div className="shell">
      <Sidebar active={doc ? null : filter} />
      {doc ? <DocumentPage id={doc[1]} /> : <DocumentsPage filter={filter} />}
      <UploadProgress />
    </div>
  );
}
