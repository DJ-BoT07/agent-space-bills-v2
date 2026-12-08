import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";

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
    mutationFn: api.upload,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["documents"] });
      window.location.hash = `#/doc/${r.id}`;
    },
  });
}
