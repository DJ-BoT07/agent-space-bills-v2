import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, CircleX, FileText, Search } from "lucide-react";

/*
 * A product preview built from this service's real output on sample bill 01 (a fictitious bill
 * from the assignment's sample set): results/01_grid_electricity_INR.json. The queue beside it
 * shows how other samples really come out. It is a static illustration, labelled as such.
 */

const STAGES = ["Reading layout", "Extracting fields", "Reconciling", "Processed"];

const QUEUE = [
  { file: "01_grid_electricity_INR.pdf", state: "ok", note: "Reconciles" },
  { file: "02_borderless_electricity_EUR.pdf", state: "ok", note: "Reconciles" },
  { file: "04_scanned_water_INR.pdf", state: "review", note: "Needs review" },
  { file: "05_keyvalue_gas_CAD.pdf", state: "bad", note: "Does not add up" },
] as const;

const HEADER = [
  ["Provider", "Westline Power Distribution Co. Ltd.", "1.00"],
  ["Customer", "Mr. Sanjay Kulkarni", "1.00"],
  ["Bill number", "WPD/2026/11/0048217", "1.00"],
  ["Bill date", "2026-11-24", "1.00"],
  ["Billing period", "2026-10-23 → 2026-11-22", "1.00"],
  ["Account no.", "170441290312", "1.00"],
] as const;

const LINES = [
  ["Fixed charge, sanctioned load", "FC-R1", "5", "KW", "130.0000", "650.00"],
  ["Energy charge, 0 to 100 kWh", "EN-S1", "100", "KWH", "4.4100", "441.00"],
  ["Energy charge, 101 to 300 kWh", "EN-S2", "200", "KWH", "7.5200", "1504.00"],
  ["Energy charge, 301 to 500 kWh", "EN-S3", "142", "KWH", "10.6900", "1517.98"],
  ["Wheeling charge", "WH-1", "442", "KWH", "1.1700", "517.14"],
] as const;

const RECON = [
  ["Charge lines (17)", "4,769.74"],
  ["Balance brought forward", "2,310.50"],
  ["Payment received", "−2,000.00"],
  ["Taxes outside the lines", "763.16"],
] as const;

function useStage(): number {
  const reduce = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [stage, setStage] = useState(reduce ? STAGES.length - 1 : 0);
  useEffect(() => {
    if (stage >= STAGES.length - 1) return;
    const t = setTimeout(() => setStage((s) => s + 1), 750);
    return () => clearTimeout(t);
  }, [stage]);
  return stage;
}

export default function DashboardPreview() {
  const stage = useStage();
  const done = stage === STAGES.length - 1;
  const pct = Math.round(((stage + 1) / STAGES.length) * 100);

  return (
    <figure className="as-app" aria-label="Product preview: sample bill 01 after processing">
      {/* window chrome */}
      <div className="as-app-bar">
        <span className="as-dots"><i /><i /><i /></span>
        <span className="as-app-crumb">Bills <span>/</span> <strong>01_grid_electricity_INR.pdf</strong></span>
        <span className={`as-status ${done ? "ok" : "run"}`}>
          {done ? <><CircleCheck size={12} /> Processed</> : <><span className="as-spinner" /> {STAGES[stage]}…</>}
        </span>
      </div>
      <div className="as-progress" aria-hidden="true"><span style={{ width: `${pct}%` }} /></div>

      <div className="as-app-body">
        {/* queue */}
        <aside className="as-queue">
          <div className="as-search"><Search size={12} /> Search bills</div>
          <div className="as-queue-label">Queue</div>
          {QUEUE.map((q, i) => (
            <div key={q.file} className={`as-queue-item ${i === 0 ? "active" : ""}`}>
              <FileText size={13} />
              <div>
                <span className="name">{q.file}</span>
                <span className={`state ${q.state}`}>
                  {q.state === "ok" ? <CircleCheck size={10} /> : q.state === "review" ? <CircleAlert size={10} /> : <CircleX size={10} />}
                  {q.note}
                </span>
              </div>
            </div>
          ))}
        </aside>

        {/* document */}
        <div className={`as-doc ${done ? "in" : ""}`}>
          <div className="as-kpis">
            <div><span>Extraction confidence</span><strong>113 / 113</strong><em className="ok">fields ≥ 0.80</em></div>
            <div><span>Line items</span><strong>17</strong><em>across 2 pages</em></div>
            <div><span>Arithmetic</span><strong className="ok">Valid</strong><em className="ok">17 / 17 checks</em></div>
            <div><span>Review</span><strong>None</strong><em>no reasons</em></div>
          </div>

          <div className="as-panels">
            <div className="as-card">
              <div className="as-card-title">Header</div>
              <dl className="as-fields">
                {HEADER.map(([k, v, c]) => (
                  <div key={k}><dt>{k}</dt><dd>{v}</dd><span className="as-conf ok">{c}</span></div>
                ))}
              </dl>
            </div>

            <div className="as-card as-recon">
              <div className="as-card-title">Reconciliation <span className="as-tag">INR</span></div>
              {RECON.map(([k, v]) => <div className="as-recon-row" key={k}><span>{k}</span><span>{v}</span></div>)}
              <div className="as-recon-row total"><span>Calculated total</span><span>5,843.40</span></div>
              <div className="as-recon-row total"><span>Declared amount due</span><span>5,843.40</span></div>
              <div className="as-recon-ok"><CircleCheck size={13} /> Difference 0.00 · within 0.01</div>
            </div>
          </div>

          <div className="as-card">
            <div className="as-card-title">Line items <span className="as-muted">5 of 17</span></div>
            <div className="as-table" role="table">
              <div className="as-tr head" role="row">
                <span>Description</span><span>Code</span><span>Qty</span><span>Unit</span><span>Rate</span><span>Total</span><span />
              </div>
              {LINES.map((l) => (
                <div className="as-tr" role="row" key={l[0]}>
                  <span>{l[0]}</span><span className="mono">{l[1]}</span><span className="num">{l[2]}</span>
                  <span>{l[3]}</span><span className="num">{l[4]}</span><span className="num">{l[5]}</span>
                  <span className="as-ok-dot" title="quantity × rate = total"><CircleCheck size={12} /></span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
      <figcaption>Illustrative preview built from the service's output on fictitious sample bill 01.</figcaption>
    </figure>
  );
}
