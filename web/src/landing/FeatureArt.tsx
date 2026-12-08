import { CircleAlert, CircleCheck, Database, FileImage, FileScan, FileText, UploadCloud } from "lucide-react";

/* Minimal product-UI illustrations for the feature cards and workflow steps. Decorative:
   each is hidden from assistive technology; the card text says the same thing. */

export function ArtExtraction() {
  return (
    <div className="art art-extract" aria-hidden="true">
      <div className="art-files">
        <span><FileText size={12} /> Text PDF</span>
        <span><FileScan size={12} /> Scanned PDF</span>
        <span><FileImage size={12} /> Image</span>
      </div>
      <div className="art-arrow" />
      <div className="art-rows">
        <div><i>issuer_name</i><b>Westline Power…</b></div>
        <div><i>document_date</i><b>2026-11-24</b></div>
        <div><i>declared_total</i><b>5843.40</b></div>
      </div>
    </div>
  );
}

export function ArtLayouts() {
  return (
    <div className="art art-layouts" aria-hidden="true">
      <div className="lay grid"><span /><span /><span /><span /><span /><span /></div>
      <div className="lay borderless"><span /><span /><span /><span /></div>
      <div className="lay cards"><span /><span /><span /><span /></div>
    </div>
  );
}

export function ArtReconcile() {
  return (
    <div className="art art-recon" aria-hidden="true">
      <div className="eq"><span>Σ lines</span>+<span>balance</span>+<span>payments</span>+<span>taxes</span></div>
      <div className="eq-res"><span>= 5843.40</span><em><CircleCheck size={11} /> matches printed</em></div>
    </div>
  );
}

export function ArtConfidence() {
  const rows = [["document_number", 100], ["recipient_name", 96], ["line_items[4].rate", 72]] as const;
  return (
    <div className="art art-conf" aria-hidden="true">
      {rows.map(([k, v]) => (
        <div key={k} className="conf-row">
          <i>{k}</i>
          <span className="meter"><span className={v >= 80 ? "ok" : "warn"} style={{ width: `${v}%` }} /></span>
          <b className={v >= 80 ? "ok" : "warn"}>{(v / 100).toFixed(2)}</b>
        </div>
      ))}
      <div className="formula">source × parse × grounding × corroboration</div>
    </div>
  );
}

export function ArtReview() {
  return (
    <div className="art art-review" aria-hidden="true">
      <div className="rv">
        <CircleAlert size={13} />
        <div>
          <b>ocr_engines_disagree</b>
          <i>line_items[3].line_total: 144.35 vs 145.35</i>
        </div>
      </div>
      <div className="rv">
        <CircleAlert size={13} />
        <div>
          <b>total_mismatch</b>
          <i>computed 163.81 vs printed 187.81</i>
        </div>
      </div>
      <div className="rv-actions"><span>Open page</span><span className="pri">Review</span></div>
    </div>
  );
}

export function ArtOutput() {
  return (
    <div className="art art-output" aria-hidden="true">
      <pre>{`{
  "document_number": "WPD/2026/11/0048217",
  "declared_total": "5843.40",
  "is_arithmetic_valid": true,
  "needs_review": false
}`}</pre>
      <div className="db"><Database size={13} /> document_headers · NUMERIC</div>
    </div>
  );
}

/* workflow steps */

export function StepUpload() {
  return (
    <div className="art step-upload" aria-hidden="true">
      <UploadCloud size={20} />
      <span>Drop a PDF, scan or photo</span>
      <div className="files"><em>bill_nov.pdf</em><em>scan_0412.png</em></div>
    </div>
  );
}

export function StepExtract() {
  return (
    <div className="art step-extract" aria-hidden="true">
      <div><i>Provider</i><b>Westline Power…</b></div>
      <div><i>Bill date</i><b>2026-11-24</b></div>
      <div><i>Line 3</i><b>200 KWH × 7.5200</b></div>
    </div>
  );
}

export function StepValidate() {
  return (
    <div className="art step-validate" aria-hidden="true">
      <div className="ok"><CircleCheck size={12} /> 17 line checks pass</div>
      <div className="ok"><CircleCheck size={12} /> Amount due reconciles</div>
      <div className="warn"><CircleAlert size={12} /> 1 field below 0.80</div>
    </div>
  );
}
