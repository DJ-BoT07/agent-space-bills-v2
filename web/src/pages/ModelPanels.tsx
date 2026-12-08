import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, CircleAlert, CircleCheck, Info, Loader2, RefreshCw, Sparkles, X } from "lucide-react";
import { api } from "../api";
import Markdown from "../Markdown";
import type { ModelCheck } from "../types";

/** "try again in 17s" in an API error message -> 17 */
function retrySeconds(err: unknown): number | null {
  const m = err instanceof Error ? err.message.match(/try again in (\d+)s/) : null;
  return m ? Number(m[1]) : null;
}

/** Seconds since `running` became true (0 when not running). */
function useElapsed(running: boolean): number {
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!running) return;
    setS(0);
    const t = setInterval(() => setS((x) => x + 1), 1000);
    return () => clearInterval(t);
  }, [running]);
  return running ? s : 0;
}

/** Counts down from `from` seconds; restarts when `from` changes. */
function useCountdown(from: number | null): number {
  const [left, setLeft] = useState(from ?? 0);
  useEffect(() => {
    setLeft(from ?? 0);
    if (!from) return;
    const t = setInterval(() => setLeft((x) => (x > 0 ? x - 1 : 0)), 1000);
    return () => clearInterval(t);
  }, [from]);
  return left;
}

function Stat({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className={`mstat ${tone}`}>
      <div className="value">{value}</div>
      <div className="label">{label}</div>
    </div>
  );
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** "header.issuer_name" -> "issuer name"; "line_items[3].line_total" -> "line 3 total" */
function fieldName(key: string): string {
  const line = key.match(/^line_items\[(\d+)\]\.(.*)$/);
  if (line) return `line ${line[1]} ${line[2].replace(/^line_/, "").replace(/_/g, " ")}`;
  return key.replace(/^header\./, "").replace(/_/g, " ");
}

/** The comparison in words, built from the result itself (no model call). */
function summarise(mc: ModelCheck): string[] {
  if (!mc.provider) return ["No model answered, so the bill keeps the rules' reading only."];
  const out: string[] = [];
  const diffs = mc.differences ?? [];
  out.push(mc.agreed.length
    ? `${mc.provider} read the bill independently and agreed with the rules on ${plural(mc.agreed.length, "field")}; those fields are now corroborated by two readers.`
    : `${mc.provider} read the bill independently but did not confirm any of the rules' fields.`);
  if (diffs.length) {
    const shown = diffs.slice(0, 3).map((d) => `the ${fieldName(d.field)} ("${d.rules}" by the rules, "${d.model}" by the model)`);
    out.push(`It read ${plural(diffs.length, "field")} differently: ${shown.join("; ")}${diffs.length > 3 ? `, and ${diffs.length - 3} more` : ""}. `
      + "Neither reading is chosen automatically: each is flagged for review, so check it against the paper bill.");
  } else if (mc.disagreed.length) {
    out.push(`It read ${plural(mc.disagreed.length, "field")} differently; each is flagged for review.`);
  } else {
    out.push("It read nothing differently.");
  }
  out.push(mc.filled_by_model.length
    ? `It also found ${plural(mc.filled_by_model.length, "value")} the rules missed (${mc.filled_by_model.slice(0, 3).map(fieldName).join(", ")}); each was kept only because its text is printed on the page.`
    : "It found nothing the rules had missed.");
  return out;
}

/** What the model did on this bill: the comparison with the rules, field by field. */
export function ModelView({ mc }: { mc: ModelCheck | null | undefined }) {
  if (!mc) {
    return (
      <ul className="reasons">
        <li className="note"><Info size={14} /> The model has not been asked about this bill: it was read by the rules only.
          Use <strong>&nbsp;Check with model&nbsp;</strong> for a second reading.</li>
      </ul>
    );
  }
  const differences = mc.differences ?? [];
  return (
    <div className="model-view">
      {mc.provider ? (
        <p className="small">
          Read by <strong>{mc.provider}</strong>{mc.ms != null && <> in {(mc.ms / 1000).toFixed(1)}s</>}, then compared
          with the rules field by field. Agreement raises confidence; a difference is flagged for review and never decided
          by either side; a value only the model found is kept only if its text is printed on the page.
        </p>
      ) : <p className="error">No model answered.</p>}
      <div className="msummary">{summarise(mc).map((s, i) => <p key={i}>{s}</p>)}</div>
      {mc.ocr_words && (
        <p className="small">
          <Info size={12} /> The two OCR engines read {plural(mc.ocr_words.asked, "word")} differently on this scan. An
          image-reading model looked at the page and sided with one engine on {mc.ocr_words.settled}
          {mc.ocr_words.no_match > 0 && <>; on {mc.ocr_words.no_match} it read something neither engine read, so those stay unread</>}
          {mc.ocr_words.unread > 0 && <>; it could not read {mc.ocr_words.unread}</>}.
          Values made of settled words keep a low OCR confidence, so a person still confirms them.
        </p>
      )}
      {(mc.notes ?? []).filter((n) => n.startsWith("model_answer_incomplete:")).map((n) => (
        <p key={n} className="muted small">
          <Info size={12} /> The model's answer left out: {n.split(":")[1].split(",").map((k) => k.replace(/_/g, " ")).join(", ")}.
          Those parts keep the rules' reading; the model added nothing there.
        </p>
      ))}
      {mc.provider && (
        <div className="mstats">
          <Stat label="agreed" value={mc.agreed.length} tone="good" />
          <Stat label="read differently" value={mc.disagreed.length} tone={mc.disagreed.length ? "bad" : "good"} />
          <Stat label="found only by the model" value={mc.filled_by_model.length} tone={mc.filled_by_model.length ? "warn" : "good"} />
        </div>
      )}
      {differences.length > 0 && (
        <>
          <div className="section-title">Read differently · flagged for review</div>
          <table className="table">
            <thead><tr><th>Field</th><th>Rules</th><th>Model</th></tr></thead>
            <tbody>
              {differences.map((d) => (
                <tr key={d.field}>
                  <td className="mono">{d.field}</td>
                  <td>{d.rules}</td>
                  <td>{d.model}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {mc.filled_by_model.length > 0 && (
        <>
          <div className="section-title">Found only by the model</div>
          <div className="key-list">{mc.filled_by_model.map((k) => <span key={k} className="chip warn mono">{k}</span>)}</div>
        </>
      )}
      {mc.agreed.length > 0 && (
        <details className="agreed">
          <summary>Agreed with the rules ({mc.agreed.length})</summary>
          <div className="key-list">{mc.agreed.map((k) => <span key={k} className="chip good mono">{k}</span>)}</div>
        </details>
      )}
      <div className="section-title">Attempts</div>
      <table className="table">
        <thead><tr><th>Provider</th><th>Result</th><th className="num">Time</th></tr></thead>
        <tbody>
          {mc.attempts.map((a, i) => (
            <tr key={i}>
              <td>{a.name}</td>
              <td>{a.ok ? <span className="chip good">answered</span> : <span className="muted small">{a.error}</span>}</td>
              <td className="num">{a.ms ? `${(a.ms / 1000).toFixed(1)}s` : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The drawer "Check with model" opens: progress while the model reads, then its result. */
export function ModelDrawer({ id, open, onClose, onDone }: {
  id: string; open: boolean; onClose: () => void; onDone: (newId: string | undefined) => void;
}) {
  const qc = useQueryClient();
  const ask = useMutation({
    mutationFn: () => api.reprocess(id, true),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["document"] });
      qc.invalidateQueries({ queryKey: ["documents"] });
      onDone(r.id);
    },
  });
  // start when opened; not again while it runs or once it has an answer for this opening
  useEffect(() => {
    if (open && ask.isIdle) ask.mutate();
    if (!open) ask.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const elapsed = useElapsed(ask.isPending);
  const wait = useCountdown(ask.isError ? retrySeconds(ask.error) : null);
  if (!open) return null;
  const result = ask.data as
    | { id?: string; model_check?: ModelCheck; review_reasons: string[]; is_arithmetic_valid: boolean }
    | undefined;
  const mc = result?.model_check;

  return (
    <>
      <div className="drawer-backdrop" onClick={ask.isPending ? undefined : onClose} />
      <aside className="drawer" role="dialog" aria-label="Check with model">
        <div className="drawer-head">
          <Bot size={18} /><strong>Check with model</strong>
          <span className="spacer" />
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="drawer-body">
          {ask.isPending && (
            <div className="drawer-progress">
              <Loader2 size={28} className="spin" />
              <div><strong>The model is reading the bill…</strong> {elapsed}s</div>
              <p className="muted small">
                Its reading is then compared with the rules field by field. A long bill is sent page by page; on a free
                tier the service waits out short rate limits, so this can take a few minutes.
              </p>
            </div>
          )}
          {ask.isError && (
            <div className="drawer-error">
              <p className="error"><CircleAlert size={14} /> {(ask.error as Error).message}</p>
              <p className="muted small">The bill's stored result is unchanged.</p>
              <button className="btn-primary" disabled={wait > 0} onClick={() => ask.mutate()}>
                <RefreshCw size={14} /> {wait > 0 ? `Try again in ${wait}s` : "Try again"}
              </button>
            </div>
          )}
          {ask.isSuccess && (
            <>
              <p className="drawer-ok"><CircleCheck size={14} /> Done. The bill was updated with the comparison below.</p>
              <ModelView mc={mc} />
              {result && (result.review_reasons.length > 0 || !result.is_arithmetic_valid) ? (
                <>
                  <div className="section-title">Why the bill still needs review</div>
                  <Explanation id={result.id ?? id} hasModel autoStart
                               version={`${result.review_reasons.join("|")}:${result.is_arithmetic_valid}`} />
                </>
              ) : result && <p className="drawer-ok"><CircleCheck size={14} /> No review reasons remain on this bill.</p>}
            </>
          )}
        </div>
      </aside>
    </>
  );
}

/** The model's plain-language explanation of the review reasons (on request, cached per bill). */
export function Explanation({ id, hasModel, version, autoStart = false }: {
  id: string; hasModel: boolean; version: string; autoStart?: boolean;
}) {
  const qc = useQueryClient();
  const key = ["explanation", id, version];
  const existing = useQuery({ queryKey: key, queryFn: () => api.explanation(id), retry: false });
  const ask = useMutation({
    mutationFn: () => api.explain(id),
    onSuccess: (data) => qc.setQueryData(key, data),
  });
  const wait = useCountdown(ask.isError ? retrySeconds(ask.error) : null);
  const exp = ask.data ?? existing.data;
  // in the drawer: once we know there is no explanation for these facts yet, write one
  useEffect(() => {
    if (autoStart && hasModel && existing.isError && ask.isIdle) ask.mutate();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart, hasModel, existing.isError]);

  if (!hasModel) return null;  // no Groq or Ollama there: no model features at all
  return (
    <div className="explain">
      <div className="explain-head">
        <Sparkles size={15} /><strong>In plain words</strong>
        {exp?.provider && <span className="muted small">· written by {exp.provider}, advice only</span>}
        <span className="spacer" />
        {hasModel && (
          <button className="pill" onClick={() => ask.mutate()} disabled={ask.isPending || wait > 0}>
            {ask.isPending ? <><Loader2 size={14} className="spin" /> Writing…</>
              : wait > 0 ? `Try again in ${wait}s`
              : exp ? <><RefreshCw size={14} /> Rewrite</> : <><Sparkles size={14} /> Explain with model</>}
          </button>
        )}
      </div>
      {ask.isError && <p className="error small">{(ask.error as Error).message}</p>}
      {exp ? <Markdown text={exp.markdown} />
        : !ask.isPending && <p className="muted small">Ask the model to explain these review reasons and what to check on the paper bill. It uses only what the service found; it does not change any value.</p>}
    </div>
  );
}
