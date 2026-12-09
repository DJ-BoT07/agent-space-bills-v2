import type { DocumentDetail, DocumentSummary, Explanation } from "./types";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

/** How far the service has got with an upload (GET /api/progress/<token>). */
export interface ServerProgress {
  stage: "file" | "layout" | "extract" | "verify" | "save";
  label: string;
  detail: string | null;
  percent: number;
  page: number | null;
  pages: number | null;
  elapsed_s: number;
  finished: boolean;
}

export interface Health {
  db: boolean;
  providers: Record<string, boolean>;
  llm_mode?: "on_demand" | "auto";
  ingest: { total: number; done: number; failed: number; running: boolean; current: string | null };
}

export const api = {
  health: () => fetch("/api/health").then((r) => json<Health>(r)),
  documents: () => fetch("/api/documents").then((r) => json<DocumentSummary[]>(r)),
  document: (id: string) => fetch(`/api/documents/${id}`).then((r) => json<DocumentDetail>(r)),
  pageUrl: (id: string, n: number) => `/api/documents/${id}/pages/${n}.png`,
  /** Upload and process a bill. XHR rather than fetch: only XHR reports upload progress.
   * `token` lets the page poll how far processing has got (api.progress). */
  upload: (file: File, token?: string, onSent?: (fraction: number) => void) =>
    new Promise<{ id: string }>((resolve, reject) => {
      const form = new FormData();
      form.append("file", file);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api/documents${token ? `?progress=${encodeURIComponent(token)}` : ""}`);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) onSent?.(e.loaded / e.total); };
      xhr.upload.onload = () => onSent?.(1);
      xhr.onerror = () => reject(new Error("the upload failed: the service could not be reached"));
      xhr.onload = () => {
        let body: { id?: string; detail?: unknown } = {};
        try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body as { id: string });
        else reject(new Error(body?.detail ? String(body.detail) : `${xhr.status} ${xhr.statusText}`));
      };
      xhr.send(form);
    }),
  progress: (token: string) => fetch(`/api/progress/${token}`).then((r) => json<ServerProgress>(r)),
  remove: async (id: string) => {
    const r = await fetch(`/api/documents/${id}`, { method: "DELETE" });
    if (!r.ok) await json(r);  // throws with the API's message
  },
  explanation: (id: string) => fetch(`/api/documents/${id}/explanation`).then((r) => json<Explanation>(r)),
  explain: (id: string) =>
    fetch(`/api/documents/${id}/explanation`, { method: "POST" }).then((r) => json<Explanation>(r)),
  /** Run Tesseract and RapidOCR on a text-layer PDF and compare them with its text (slow: OCR). */
  ocrComparison: (id: string) =>
    fetch(`/api/documents/${id}/ocr-comparison`, { method: "POST" }).then((r) => json<unknown>(r)),
  reprocess: (id: string, model = false) =>
    fetch(`/api/documents/${id}/reprocess${model ? "?model=true" : ""}`, { method: "POST" })
      .then((r) => json<{ id: string }>(r)),
};

/** Save any JSON-serialisable value as a file (client-side export). */
export function downloadJson(name: string, data: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
