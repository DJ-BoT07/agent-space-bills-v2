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
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return fetch("/api/documents", { method: "POST", body: form }).then((r) => json<{ id: string }>(r));
  },
  remove: async (id: string) => {
    const r = await fetch(`/api/documents/${id}`, { method: "DELETE" });
    if (!r.ok) await json(r);  // throws with the API's message
  },
  explanation: (id: string) => fetch(`/api/documents/${id}/explanation`).then((r) => json<Explanation>(r)),
  explain: (id: string) =>
    fetch(`/api/documents/${id}/explanation`, { method: "POST" }).then((r) => json<Explanation>(r)),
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
