import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bot, Info, Loader2, ScanText } from "lucide-react";
import { api } from "../api";
import type { OcrComparison, OcrWord } from "../types";

type Filter = "main" | "second" | "all";
type Outcome = { label: string; tone: "good" | "bad" | "warn" | "neutral" | "ai"; title: string };

/** How the word ended up, in words a person reads. On a text-layer PDF the yardstick is the
 * PDF's own text; on a scan it is whether the two engines agree. */
export function wordOutcome(w: OcrWord): Outcome {
  if (w.matches_text_layer === true)
    return { label: "matches PDF", tone: "good", title: "An engine read exactly what the PDF's text layer says here." };
  if (w.matches_text_layer === false)
    return { label: "differs from PDF", tone: "warn",
             title: "No engine reading equals the PDF's text here: an OCR misread on a clean page, or a PDF whose hidden text differs from what is printed." };
  if (w.text_layer === null && w.matches_text_layer === null)
    return { label: "no PDF text", tone: "neutral", title: "The engines found text where the PDF's text layer has none (often a logo or a picture)." };
  if (w.check === "agree" && w.by?.startsWith("vision:"))
    return { label: "settled by image model", tone: "ai",
             title: "The image model read the same characters as one engine: two readers agree, so the word is used (a person still confirms it)." };
  if (w.check === "agree")
    return { label: "engines agree", tone: "good", title: "Tesseract and RapidOCR read the same characters here." };
  if (w.check === "disagree")
    return { label: "read differently", tone: "bad",
             title: "The engines read different characters here. A number made of this word (an amount, quantity or rate) is left null rather than guessed; other fields (names, dates, bill no.) keep Tesseract's reading with a low confidence, for review." };
  return { label: "Tesseract only", tone: "neutral", title: "RapidOCR found no text here, so nothing confirms or contradicts Tesseract." };
}

function OutcomeChip({ w }: { w: OcrWord }) {
  const o = wordOutcome(w);
  return o.tone === "ai"
    ? <span className="ai-chip" title={o.title}><Bot size={10} /> {o.label}</span>
    : <span className={`chip ${o.tone}`} title={o.title}>{o.label}</span>;
}

function Tess({ w }: { w: OcrWord }) {
  const [first, ...others] = w.tesseract;
  return (
    <>
      <span className="mono">{first?.text}</span> <span className="muted small">{Math.round((first?.conf ?? 0) * 100)}%</span>
      {others.map((t, i) => (
        <div key={i} className="muted small" title="Tesseract's other pass">
          or <span className="mono">{t.text}</span> {Math.round(t.conf * 100)}%
        </div>
      ))}
    </>
  );
}

function Rapid({ w }: { w: OcrWord }) {
  if (!w.rapidocr) return <span className="null">no text</span>;
  const line = w.rapidocr.length > 42 ? `${w.rapidocr.slice(0, 40)}…` : w.rapidocr;
  return (
    <>
      <span className="mono" title={`RapidOCR read this line: ${w.rapidocr}`}>{line}</span>
      {w.check === "agree" && w.by === "rapidocr" && <div className="muted small">holds <span className="mono">{w.text}</span></div>}
    </>
  );
}

function Model({ w }: { w: OcrWord }) {
  if (w.model === null) return <span className="muted small">not asked</span>;
  if (w.model === "") return <span className="null">could not read</span>;
  const used = w.by?.startsWith("vision:");
  return (
    <span className={used ? "mono" : "mono muted"}
          title={used ? "Matches one engine's reading: used" : "Neither engine read this, so it is not used (the model's own readings are not trusted alone)"}>
      {w.model}{!used && <span className="small"> · not used</span>}
    </span>
  );
}

function WordTable({ words, textLayer, selected, onSelect }: {
  words: OcrWord[]; textLayer: boolean; selected: string | null; onSelect: (id: string) => void;
}) {
  return (
    <div className="table-scroll">
      <table className="table ocr-table">
        <thead>
          <tr>
            {textLayer && <th>PDF text</th>}
            <th>Tesseract</th><th>RapidOCR (its line)</th>
            {!textLayer && <><th>Image model</th><th>Kept</th></>}
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {words.map((w) => (
            <tr key={w.id} className={`clickable ${selected === w.id ? "selected" : ""}`} onClick={() => onSelect(w.id)}>
              {textLayer && <td>{w.text_layer ? <span className="mono">{w.text_layer}</span> : <span className="null">none</span>}</td>}
              <td><Tess w={w} /></td>
              <td><Rapid w={w} /></td>
              {!textLayer && (
                <>
                  <td><Model w={w} /></td>
                  <td>
                    <span className="mono">{w.text}</span>
                    {w.check === "disagree" && (
                      <div className="muted small" title="Names, dates and ids keep Tesseract's reading with a low confidence; an amount, quantity or rate made of this word is refused (null)">
                        unconfirmed
                      </div>
                    )}
                  </td>
                </>
              )}
              <td><OutcomeChip w={w} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A text-layer bill before the engines were run on it. */
function RunCheck({ docId }: { docId: string }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => api.ocrComparison(docId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["document", docId] }),
  });
  return (
    <div className="ocr-empty">
      <ScanText size={22} />
      <p>
        This PDF carries its own text layer, so the service reads that text directly: exact characters, no OCR needed.
        Tesseract and RapidOCR were not used on it.
      </p>
      <p className="muted small">
        You can still run both engines on its pages and compare their readings with the PDF's text, word by word. It shows how
        the engines do on this layout, and whether the PDF's hidden text matches what is printed. It takes about 10–15 seconds
        a page and changes nothing on the bill.
      </p>
      <button className="btn-primary inline" onClick={() => run.mutate()} disabled={run.isPending}>
        {run.isPending ? <><Loader2 size={14} className="spin" /> Reading the pages…</> : <><ScanText size={14} /> Run the OCR engines</>}
      </button>
      {run.isError && <p className="error small">{(run.error as Error).message}</p>}
    </div>
  );
}

/** The OCR tab: how Tesseract, RapidOCR and (on request) the image model read this bill. */
export function OcrView({ docId, ocr, field, fieldLabel, selectedWord, onSelectWord }: {
  docId: string; ocr: OcrComparison | null | undefined; field: string | null; fieldLabel: (key: string) => string;
  selectedWord: string | null; onSelectWord: (id: string) => void;
}) {
  const [filter, setFilter] = useState<Filter>("main");
  const byId = useMemo(() => Object.fromEntries((ocr?.words ?? []).map((w) => [w.id, w])), [ocr]);
  if (!ocr) return <RunCheck docId={docId} />;

  const textLayer = ocr.mode === "text_layer";
  const fieldWords = field ? (ocr.fields[field] ?? []).map((id) => byId[id]).filter(Boolean) : [];
  const sum = (k: keyof OcrComparison["pages"][number]) => ocr.pages.reduce((n, p) => n + (Number(p[k]) || 0), 0);
  const total = sum("words");
  const pct = (n: number) => (total ? Math.round((100 * n) / total) : 0);

  // the list under the field: on a text-layer PDF, words that differ from its text (or where the
  // engines disagree); on a scan, words the engines read differently (or the model settled)
  const differ = ocr.words.filter((w) => textLayer ? w.matches_text_layer === false : w.check === "disagree");
  const second = ocr.words.filter((w) => textLayer ? w.check === "disagree" : !!w.by?.startsWith("vision:"));
  const listed = ocr.words.filter((w) => textLayer ? (w.matches_text_layer === false || w.check === "disagree")
    : (w.check === "disagree" || !!w.by?.startsWith("vision:")));
  const shown = filter === "main" ? differ : filter === "second" ? second : listed;
  const filters: [Filter, string, number][] = textLayer
    ? [["main", "differ from PDF text", differ.length], ["second", "engines differ", second.length], ["all", "all", listed.length]]
    : [["main", "still differ", differ.length], ["second", "settled by model", second.length], ["all", "all", listed.length]];

  return (
    <div className="ocr-view">
      {textLayer ? (
        <p className="small">
          This PDF's own <strong>text layer</strong> is what the bill was read from. Here <strong>Tesseract</strong> (two passes)
          and <strong>RapidOCR</strong> were run on its pages as well, and each word they read is compared with the PDF's text at
          that spot. Nothing on the bill changed.
        </p>
      ) : (
        <p className="small">
          This bill has no usable text layer, so it was read by OCR. <strong>Tesseract</strong> reads every word (two passes);
          {" "}<strong>RapidOCR</strong>, a second engine with different models, reads each line as a check
          {ocr.image_model
            ? <>; <strong>{ocr.image_model}</strong>, an image-reading model, was asked about the words the two read differently.</>
            : <>. An image-reading model can be asked about the words they read differently with <strong>Check with AI model</strong>.</>}
        </p>
      )}
      {ocr.note && <p className="muted small"><Info size={12} /> {ocr.note}</p>}

      {textLayer ? (
        <div className="mstats ocr-stats">
          <div className="mstat good"><div className="value">{sum("match_text_layer")}</div><div className="label">match the PDF text · {pct(sum("match_text_layer"))}%</div></div>
          <div className={`mstat ${sum("differ_text_layer") ? "warn" : "good"}`}><div className="value">{sum("differ_text_layer")}</div><div className="label">differ from the PDF text</div></div>
          <div className="mstat"><div className="value">{sum("agree")}</div><div className="label">engines agree with each other</div></div>
          <div className={`mstat ${sum("disagree") ? "bad" : ""}`}><div className="value">{sum("disagree")}</div><div className="label">engines read differently</div></div>
        </div>
      ) : (
        <div className="mstats ocr-stats">
          <div className="mstat good"><div className="value">{sum("agree")}</div><div className="label">engines agree · {pct(sum("agree"))}%</div></div>
          <div className="mstat bad"><div className="value">{sum("disagree")}</div><div className="label">read differently</div></div>
          <div className="mstat"><div className="value">{sum("unchecked")}</div><div className="label">Tesseract only</div></div>
          <div className={`mstat ${sum("settled_by_model") ? "good" : ""}`}>
            <div className="value">{ocr.image_model ? sum("settled_by_model") : "–"}</div>
            <div className="label">{ocr.image_model ? `settled by image model · of ${sum("asked_model")}` : "image model not asked"}</div>
          </div>
        </div>
      )}
      {ocr.pages.length > 1 && (
        <table className="table">
          <thead>
            <tr><th>Page</th><th className="num">Words</th>
              {textLayer ? <><th className="num">Match PDF</th><th className="num">Differ</th></> : <><th className="num">Agree</th><th className="num">Differ</th><th className="num">Settled</th></>}
            </tr>
          </thead>
          <tbody>
            {ocr.pages.map((p) => (
              <tr key={p.page}><td>{p.page}</td><td className="num">{p.words}</td>
                {textLayer
                  ? <><td className="num">{p.match_text_layer}</td><td className="num">{p.differ_text_layer}</td></>
                  : <><td className="num">{p.agree}</td><td className="num">{p.disagree}</td><td className="num">{p.settled_by_model}</td></>}
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <div className="section-title">{field ? <>Readings of “{fieldLabel(field)}”</> : "Readings of a field"}</div>
      {!field && <p className="muted small"><Info size={12} /> Select a field (a box on the page, or a row in Header or Line items) to see how each reader read its words.</p>}
      {field && fieldWords.length === 0 && <p className="muted small">No OCR words were found where this field is printed (it may be null or a default).</p>}
      {fieldWords.length > 0 && <WordTable words={fieldWords} textLayer={textLayer} selected={selectedWord} onSelect={onSelectWord} />}

      <div className="section-title ocr-head">
        {textLayer ? "Words where a reader differs" : "Words the engines read differently"}
        <span className="spacer" />
        <div className="segmented" role="group" aria-label="Which words">
          {filters.map(([k, label, n]) => (
            <button key={k} className={filter === k ? "active" : ""} onClick={() => setFilter(k)}>
              {label} <span className="count">{n}</span>
            </button>
          ))}
        </div>
      </div>
      {shown.length > 0
        ? <WordTable words={shown} textLayer={textLayer} selected={selectedWord} onSelect={onSelectWord} />
        : <p className="muted small">No words here.</p>}
      <p className="muted small">Click a word to find it on the page. Its box is outlined there while this tab is open.</p>
    </div>
  );
}
