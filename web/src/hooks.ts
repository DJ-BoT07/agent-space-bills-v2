import { useSyncExternalStore } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, type ServerProgress } from "./api";

/** The upload in flight, shared by every upload button and the one progress panel. */
export interface UploadState {
  name: string;
  size: number;
  startedAt: number;
  sent: number;  // 0..1 of the file's bytes
  server: ServerProgress | null;  // null until the service reports
  status: "uploading" | "processing" | "done" | "error";
  error?: string;
}

let current: UploadState | null = null;
const listeners = new Set<() => void>();
function setUpload(next: UploadState | null) {
  current = next;
  listeners.forEach((l) => l());
}
function patchUpload(p: Partial<UploadState>) {
  if (current) setUpload({ ...current, ...p });
}
export function dismissUpload() { setUpload(null); }

export function useUploadState(): UploadState | null {
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => current);
}

function token(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

async function uploadWithProgress(file: File): Promise<{ id: string }> {
  const t = token();
  setUpload({ name: file.name, size: file.size, startedAt: Date.now(), sent: 0, server: null, status: "uploading" });
  let polling = true;
  const poll = async () => {
    while (polling) {
      try {
        const server = await api.progress(t);
        if (polling) patchUpload({ server, status: "processing" });
      } catch { /* not started yet, or gone: keep the last state */ }
      await new Promise((r) => setTimeout(r, 700));
    }
  };
  void poll();
  try {
    const r = await api.upload(file, t, (sent) => patchUpload({ sent }));
    polling = false;
    patchUpload({ status: "done", sent: 1 });
    setTimeout(() => { if (current?.status === "done") setUpload(null); }, 2500);
    return r;
  } catch (e) {
    polling = false;
    patchUpload({ status: "error", error: (e as Error).message });
    throw e;
  }
}

/** Delete an uploaded bill after the person confirms; refresh the list. */
export function useDelete(onDone?: () => void) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: api.remove,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      onDone?.();
    },
    onError: (e) => window.alert(`Could not delete: ${(e as Error).message}`),
  });
  return {
    ...m,
    ask: (id: string, name: string) => {
      if (window.confirm(`Delete "${name}"?

Its results, page images and the uploaded file are removed. This cannot be undone.`)) {
        m.mutate(id);
      }
    },
  };
}

/** Upload a bill, refresh the list, open the processed bill. */
export function useUpload() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: uploadWithProgress,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      window.location.hash = `#/doc/${r.id}`;
    },
  });
}
