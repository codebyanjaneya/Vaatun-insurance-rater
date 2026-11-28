"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "@/lib/api/client";
import type { DocumentListItem } from "@/lib/api/types";

// The documents API offers newest-first cursor pagination only (no server-side search or status filter), so the
// history is loaded page by page and searched/filtered on the client.
// shortcut: loads at most MAX_PAGES x 100 documents; add server-side search/filter params if accounts grow past that.
const PAGE = 100;
const MAX_PAGES = 10;

export type DocumentsState =
  | { kind: "loading" }
  | { kind: "error"; error: ApiError }
  | { kind: "ready"; items: DocumentListItem[]; truncated: boolean };

export function useDocuments(maxPages = MAX_PAGES) {
  const [state, setState] = useState<DocumentsState>({ kind: "loading" });

  const load = useCallback(async () => {
    setState({ kind: "loading" });
    try {
      const items: DocumentListItem[] = [];
      let cursor: string | undefined;
      let pages = 0;
      do {
        const page = await api.listDocuments({ limit: PAGE, before: cursor });
        items.push(...page.items);
        cursor = page.next_cursor ?? undefined;
        pages += 1;
      } while (cursor && pages < maxPages);
      setState({ kind: "ready", items, truncated: Boolean(cursor) });
    } catch (e) {
      setState({ kind: "error", error: e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)) });
    }
  }, [maxPages]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data load
    void load();
  }, [load]);

  return { state, reload: load };
}

export function errorText(e: ApiError) {
  if (e.code === "not_invited") return "Your account has not been approved yet. Ask your administrator to enable it.";
  if (e.status === 401) return "Your session has ended. Please sign in again.";
  if (e.code === "network_error") return e.message;
  return `The rating service returned an error (${e.code}). Please try again.`;
}
