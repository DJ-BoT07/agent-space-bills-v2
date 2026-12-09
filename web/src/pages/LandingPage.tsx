import { useEffect, useRef, useState } from "react";
import {
  ArrowRight, Boxes, Braces, CircleAlert, CircleCheck, Cpu, Database, FileSearch, GitBranch, Layers, Menu, ScanLine,
  Server, ShieldCheck, X,
} from "lucide-react";
import { useUpload } from "../hooks";
import DashboardPreview from "../landing/DashboardPreview";
import {
  ArtConfidence, ArtExtraction, ArtLayouts, ArtOutput, ArtReconcile, ArtReview, StepExtract, StepUpload, StepValidate,
} from "../landing/FeatureArt";
import { Logo, REPO, Reveal, SectionHead, SectionLink, Wordmark, scrollToId } from "../landing/parts";
import "../landing/landing.css";

const NAV = [
  { to: "product", label: "Product" },
  { to: "how", label: "How it works" },
  { to: "features", label: "Features" },
  { to: "developers", label: "Developers" },
];

/* ------------------------------------------------------------------ navigation */

function Nav({ onStart, busy }: { onStart: () => void; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 8);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  return (
    <header className={`as-nav ${scrolled ? "scrolled" : ""}`}>
      <div className="as-container as-nav-inner">
        <Wordmark />
        <nav className="as-nav-links" aria-label="Sections">
          {NAV.map((n) => <SectionLink key={n.to} to={n.to}>{n.label}</SectionLink>)}
        </nav>
        <div className="as-nav-actions">
          <a className="as-link" href="#/bills">Open app</a>
          <button className="as-btn primary sm" onClick={onStart} disabled={busy}>{busy ? "Processing…" : "Get started"}</button>
          <button className="as-menu-btn" aria-label={open ? "Close menu" : "Open menu"} aria-expanded={open}
                  onClick={() => setOpen((o) => !o)}>
            {open ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>
      {open && (
        <nav className="as-mobile-menu" aria-label="Sections">
          {NAV.map((n) => <SectionLink key={n.to} to={n.to} onClick={() => setOpen(false)}>{n.label}</SectionLink>)}
          <a href="#/bills">Open app</a>
        </nav>
      )}
    </header>
  );
}

/* ------------------------------------------------------------------ hero */

/** A short looping animation of a PDF becoming structured data. Muted, inline and decorative;
 * with reduced motion it does not play by itself (the first frame shows, with controls). */
function HeroVideo() {
  const reduce = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  return (
    <figure className="as-hero-video">
      <video src="/landing/hero.mp4" poster="/landing/hero-poster.jpg" width={720} height={720}
             muted loop playsInline preload="metadata" autoPlay={!reduce} controls={reduce}
             aria-label="Animation: a PDF bill turning into structured data" />
    </figure>
  );
}

function Hero({ onStart, busy, error }: { onStart: () => void; busy: boolean; error?: string }) {
  return (
    <section className="as-hero" id="product">
      <div className="as-glow" aria-hidden="true" />
      <div className="as-container">
        <div className="as-hero-split">
        <Reveal className="as-hero-copy">
          <span className="as-eyebrow">Document intelligence, reimagined</span>
          <h1>From messy documents{" "}<br />to data you can trust.</h1>
          <p className="as-lead">
            Extract, structure, and reconcile complex utility and telecom bills with intelligent document processing.
            Every number traceable. Every discrepancy visible.
          </p>
          <div className="as-cta">
            <button className="as-btn primary" onClick={onStart} disabled={busy}>
              {busy ? "Processing…" : "Start processing"} <ArrowRight size={15} />
            </button>
            <a className="as-btn ghost" href="#/bills">Explore the platform</a>
          </div>
          {error && <p className="as-error" role="alert">{error}</p>}
          <p className="as-hero-note">Built for accuracy. Designed for operational scale.</p>
        </Reveal>
        <Reveal delay={60} className="as-hero-media">
          <HeroVideo />
        </Reveal>
        </div>
        <Reveal delay={120} className="as-hero-visual">
          <DashboardPreview />
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ problem */

const PROBLEMS = [
  { icon: <Layers size={16} />, title: "Unstructured by default",
    text: "Every provider has a different layout, language, number format and structure. 1.287 is a thousand in Berlin and one in Boston." },
  { icon: <CircleAlert size={16} />, title: "Extraction isn't enough",
    text: "A number can be read correctly and still disagree with the rest of the bill. Reading is only half the job." },
  { icon: <ShieldCheck size={16} />, title: "Errors shouldn't go unnoticed",
    text: "Low-confidence fields and discrepancies need to be visible before the data reaches a ledger, a payment or a report." },
];

function Problem() {
  return (
    <section className="as-section">
      <div className="as-container">
        <SectionHead eyebrow="The problem" title="Documents were never meant to be your database." />
        <div className="as-grid-3">
          {PROBLEMS.map((p, i) => (
            <Reveal key={p.title} delay={i * 80} className="as-problem">
              <span className="as-ico">{p.icon}</span>
              <h3>{p.title}</h3>
              <p>{p.text}</p>
            </Reveal>
          ))}
        </div>
        <Reveal className="as-statement">
          <p>Agent Space doesn't just read documents. <span>It checks whether the data makes sense.</span></p>
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ how it works */

const STEPS = [
  { n: "01", title: "Upload", art: <StepUpload />,
    text: "Drop in PDFs or scanned documents. Agent Space handles different layouts and formats." },
  { n: "02", title: "Extract", art: <StepExtract />,
    text: "Headers, line items, units, currencies and financial values are identified and normalised." },
  { n: "03", title: "Validate", art: <StepValidate />,
    text: "Totals are reconciled, every field is scored, and anything that needs a person is flagged." },
];

function HowItWorks() {
  return (
    <section className="as-section" id="how">
      <div className="as-container">
        <SectionHead eyebrow="How it works" title="From document to verified data in three steps." />
        <ol className="as-steps">
          {STEPS.map((s, i) => (
            <li key={s.n}>
              <Reveal delay={i * 100} className="as-step">
                {s.art}
                <div className="as-step-meta"><span className="as-step-n">{s.n}</span><h3>{s.title}</h3></div>
                <p>{s.text}</p>
              </Reveal>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ features */

const FEATURES = [
  { title: "Intelligent extraction", text: "Structured fields from text-based PDFs, scanned PDFs and images, read with OCR where there is no text layer.", art: <ArtExtraction />, span: "wide" },
  { title: "Layout-aware processing", text: "Bordered and borderless tables, wrapped descriptions and key-value cards, without a template per provider.", art: <ArtLayouts /> },
  { title: "Financial reconciliation", text: "Line totals, balance brought forward, payments, taxes and the declared amount due, checked to the cent.", art: <ArtReconcile /> },
  { title: "Confidence scoring", text: "Every field is scored from evidence the service can show, with the page and position it came from.", art: <ArtConfidence /> },
  { title: "Human-in-the-loop review", text: "Uncertain values and discrepancies are surfaced with a reason, instead of quietly accepted as guesses.", art: <ArtReview /> },
  { title: "Structured data output", text: "Normalised JSON per document and records in PostgreSQL, with money stored as NUMERIC, never floating point.", art: <ArtOutput />, span: "full" },
];

function Features() {
  return (
    <section className="as-section" id="features">
      <div className="as-container">
        <SectionHead eyebrow="Features" title="Everything needed to trust extracted data." />
        <div className="as-bento">
          {FEATURES.map((f, i) => (
            <Reveal key={f.title} delay={(i % 3) * 80} className={`as-feature ${f.span ?? ""}`}>
              {f.art}
              <div className="as-feature-copy"><h3>{f.title}</h3><p>{f.text}</p></div>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ trust */

const PRINCIPLES = [
  { title: "Store what the document prints.", text: "If a bill's own figures don't add up, they are kept exactly as printed. Nothing is changed to make the total come out right." },
  { title: "Prefer null over a guess.", text: "A field that isn't on the page, or can't be read reliably, stays empty. An invented code or id is worse than a missing one." },
  { title: "Flag, don't hide.", text: "Uncertain or inconsistent values are sent for review with the reason, so a person decides before the data is used." },
];

function Trust() {
  return (
    <section className="as-section as-trust">
      <div className="as-container as-trust-grid">
        <div>
          <SectionHead eyebrow="Accuracy & trust" title="Never silently turn uncertainty into data."
                       lead="Every extracted value should be traceable. Every discrepancy should be explainable." />
          <ul className="as-principles">
            {PRINCIPLES.map((p, i) => (
              <Reveal key={p.title} delay={i * 80}>
                <li><CircleCheck size={16} /><div><strong>{p.title}</strong><span>{p.text}</span></div></li>
              </Reveal>
            ))}
          </ul>
        </div>
        <Reveal delay={120}>
          <div className="as-recon-panel" aria-label="Illustrative reconciliation with a discrepancy">
            <div className="as-recon-head">
              <span>Reconciliation</span>
              <span className="as-pill warn"><CircleAlert size={12} /> Review required</span>
            </div>
            <div className="as-recon-figs">
              <div><span>Declared amount</span><strong>₹12,450.00</strong><em>as printed on the bill</em></div>
              <div><span>Calculated amount</span><strong>₹12,430.00</strong><em>lines + adjustments + taxes</em></div>
            </div>
            <div className="as-recon-diff">
              <span>Difference</span>
              <strong>₹20.00</strong>
            </div>
            <div className="as-recon-reasons">
              <div><CircleAlert size={13} /><code>total_mismatch</code> computed 12430.00 vs printed 12450.00</div>
              <div><CircleCheck size={13} /> Values stored as printed · <code>is_arithmetic_valid = false</code></div>
            </div>
            <span className="as-illustrative">Illustrative sample data</span>
          </div>
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ developers */

const PIPE = [
  { icon: <FileSearch size={15} />, label: "Document input", sub: "PDF · scan · image" },
  { icon: <ScanLine size={15} />, label: "Extraction engine", sub: "layout rules · OCR · optional model" },
  { icon: <Braces size={15} />, label: "Normalisation", sub: "ISO dates · decimals · unit codes" },
  { icon: <CircleCheck size={15} />, label: "Reconciliation", sub: "checks · confidence · review" },
  { icon: <Database size={15} />, label: "PostgreSQL / JSON", sub: "rows · one file per document" },
];

const CAPS = [
  { icon: <Boxes size={15} />, title: "API-friendly architecture", text: "A REST API to upload, read, reprocess and delete documents, plus a health endpoint." },
  { icon: <Cpu size={15} />, title: "Pluggable model providers", text: "Any OpenAI-compatible endpoint or a local Ollama, chosen by environment variables, with health checks and fallback." },
  { icon: <ScanLine size={15} />, title: "OCR and PDF processing", text: "Text layers read directly; scans deskewed and read by two OCR engines that must agree." },
  { icon: <Braces size={15} />, title: "Structured outputs", text: "One schema for every document: header, line items, flags, review reasons and per-field confidence." },
  { icon: <Server size={15} />, title: "Self-hosting", text: "One docker compose up starts the database, migrations, the service and the UI. No external key required." },
];

function Developers() {
  return (
    <section className="as-section" id="developers">
      <div className="as-container">
        <SectionHead eyebrow="Developers" title="Designed to fit into your existing infrastructure."
                     lead="Build document workflows that stay flexible as your infrastructure evolves: every model sits behind an adapter, so moving from a hosted API to a local model is configuration, not a rewrite." />
        <Reveal className="as-pipe" aria-label="Processing pipeline">
          {PIPE.map((p, i) => (
            <div className="as-pipe-node" key={p.label}>
              <span className="as-ico sm">{p.icon}</span>
              <div><strong>{p.label}</strong><span>{p.sub}</span></div>
              {i < PIPE.length - 1 && <span className="as-pipe-arrow" aria-hidden="true"><ArrowRight size={14} /></span>}
            </div>
          ))}
        </Reveal>
        <div className="as-dev-grid">
          <Reveal className="as-code">
            <div className="as-code-bar"><span className="as-dots"><i /><i /><i /></span><span>terminal</span></div>
            <pre>
              <span className="c"># process a bill</span>{"\n"}
              <span className="p">$</span> curl -F "file=@bill.pdf" localhost:8000/api/documents{"\n\n"}
              {"{"}{"\n"}
              {"  "}<span className="k">"header"</span>: {"{"} <span className="k">"document_number"</span>: <span className="s">"WPD/2026/11/0048217"</span>, … {"}"},{"\n"}
              {"  "}<span className="k">"line_items"</span>: [ … ],{"\n"}
              {"  "}<span className="k">"is_arithmetic_valid"</span>: <span className="b">true</span>,{"\n"}
              {"  "}<span className="k">"needs_review"</span>: <span className="b">false</span>,{"\n"}
              {"  "}<span className="k">"confidence"</span>: {"{"} <span className="k">"header.declared_total"</span>: <span className="s">"1.000"</span>, … {"}"}{"\n"}
              {"}"}
            </pre>
          </Reveal>
          <ul className="as-caps">
            {CAPS.map((c, i) => (
              <Reveal key={c.title} delay={i * 60}>
                <li><span className="as-ico sm">{c.icon}</span><div><strong>{c.title}</strong><span>{c.text}</span></div></li>
              </Reveal>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ final cta + footer */

function FinalCta({ onStart, busy }: { onStart: () => void; busy: boolean }) {
  return (
    <section className="as-section as-final">
      <div className="as-glow bottom" aria-hidden="true" />
      <Reveal className="as-container as-final-inner">
        <h2>Your documents contain the data.<br />Put it to work.</h2>
        <p>Start transforming unstructured bills into reliable, structured information.</p>
        <div className="as-cta center">
          <button className="as-btn primary" onClick={onStart} disabled={busy}>
            {busy ? "Processing…" : "Get started"} <ArrowRight size={15} />
          </button>
          <SectionLink to="how" className="as-btn ghost">Explore the workflow</SectionLink>
        </div>
      </Reveal>
    </section>
  );
}

function Footer() {
  return (
    <footer className="as-footer">
      <div className="as-container as-footer-inner">
        <div className="as-footer-brand">
          <a className="as-wordmark" href="#/" aria-label="Agent Space home"><Logo /><span>Agent Space</span></a>
          <p>Document intelligence that extracts, validates and reconciles financial data from operational documents.</p>
        </div>
        <nav className="as-footer-links" aria-label="Footer">
          <SectionLink to="product">Product</SectionLink>
          <SectionLink to="developers">Developers</SectionLink>
          <a href={`${REPO}#readme`} target="_blank" rel="noreferrer">Documentation</a>
          <a href={REPO} target="_blank" rel="noreferrer"><GitBranch size={13} /> GitHub</a>
          <a href={`${REPO}/issues`} target="_blank" rel="noreferrer">Contact</a>
        </nav>
      </div>
      <div className="as-container as-footer-base">
        <span>© {new Date().getFullYear()} Agent Space</span>
        <a href="/api/health" target="_blank" rel="noreferrer">Service status</a>
      </div>
    </footer>
  );
}

/* ------------------------------------------------------------------ page */

export default function LandingPage() {
  const upload = useUpload();
  const input = useRef<HTMLInputElement>(null);
  const start = () => input.current?.click();
  const busy = upload.isPending;
  useEffect(() => { document.title = "Agent Space · Document intelligence"; return () => { document.title = "Bill review"; }; }, []);

  return (
    <div className="as">
      <a className="as-skip" href="#main" onClick={(e) => { e.preventDefault(); scrollToId("main"); }}>Skip to content</a>
      <input ref={input} type="file" accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff" hidden
             onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])} />
      <Nav onStart={start} busy={busy} />
      <main id="main">
        <Hero onStart={start} busy={busy} error={upload.isError ? (upload.error as Error).message : undefined} />
        <Problem />
        <HowItWorks />
        <Features />
        <Trust />
        <Developers />
        <FinalCta onStart={start} busy={busy} />
      </main>
      <Footer />
    </div>
  );
}
