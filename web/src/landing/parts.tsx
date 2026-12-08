import React, { useEffect, useRef, useState, type ReactNode } from "react";

export const REPO = "https://github.com/DJ-BoT07/agent-space-bills";

/** Agent Space mark: a document whose rows resolve into a checked grid. */
export function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="1" y="1" width="22" height="22" rx="6" fill="url(#as-g)" />
      <rect x="6" y="6.5" width="8" height="2" rx="1" fill="#fff" opacity="0.55" />
      <rect x="6" y="11" width="12" height="2" rx="1" fill="#fff" opacity="0.8" />
      <rect x="6" y="15.5" width="5" height="2" rx="1" fill="#fff" />
      <circle cx="16.5" cy="16.5" r="2.25" fill="#fff" />
      <defs>
        <linearGradient id="as-g" x1="1" y1="1" x2="23" y2="23" gradientUnits="userSpaceOnUse">
          <stop stopColor="#8b5cf6" />
          <stop offset="1" stopColor="#4f46e5" />
        </linearGradient>
      </defs>
    </svg>
  );
}

export function Wordmark() {
  return (
    <a className="as-wordmark" href="#/" aria-label="Agent Space home">
      <Logo />
      <span>Agent Space</span>
    </a>
  );
}

/** Scroll to a section without changing the hash route (#/ stays the landing page). */
export function scrollToId(id: string) {
  const el = document.getElementById(id);
  if (!el) return;
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
}

export function SectionLink({ to, children, className, onClick }: {
  to: string; children: ReactNode; className?: string; onClick?: () => void;
}) {
  return (
    <a href={`#${to}`} className={className}
       onClick={(e) => { e.preventDefault(); onClick?.(); scrollToId(to); }}>
      {children}
    </a>
  );
}

/** Fades content in once it scrolls into view (instantly with reduced motion). */
export function Reveal({ children, delay = 0, className = "" }: { children: ReactNode; delay?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (!("IntersectionObserver" in window)) { setShown(true); return; }
    const io = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) { setShown(true); io.disconnect(); }
    }, { rootMargin: "0px 0px -10% 0px" });
    io.observe(el);
    const fallback = window.setTimeout(() => {
      const r = el.getBoundingClientRect();
      if (r.top < window.innerHeight) setShown(true);  // in view but never reported: show it
    }, 1500);
    return () => { io.disconnect(); window.clearTimeout(fallback); };
  }, []);
  return (
    <div ref={ref} className={`as-reveal ${shown ? "in" : ""} ${className}`}
         style={{ ["--d" as string]: `${delay}ms` } as React.CSSProperties}>
      {children}
    </div>
  );
}

export function SectionHead({ eyebrow, title, lead, center = false }: {
  eyebrow: string; title: ReactNode; lead?: ReactNode; center?: boolean;
}) {
  return (
    <Reveal className={`as-head ${center ? "center" : ""}`}>
      <span className="as-eyebrow">{eyebrow}</span>
      <h2>{title}</h2>
      {lead && <p>{lead}</p>}
    </Reveal>
  );
}
