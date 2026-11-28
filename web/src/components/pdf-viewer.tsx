"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Loader2, Maximize2, Minimize2, Minus, Plus, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { api } from "@/lib/api/client";

type PdfJs = typeof import("pdfjs-dist");
type PDFDocumentProxy = import("pdfjs-dist").PDFDocumentProxy;
type PDFDocumentLoadingTask = import("pdfjs-dist").PDFDocumentLoadingTask;

// pdf.js is bundled with the app and its worker is served from /public: the PDF never goes to any other service.
let pdfjs: Promise<PdfJs> | null = null;
function loadPdfJs() {
  pdfjs ??= import("pdfjs-dist").then((m) => {
    m.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
    return m;
  });
  return pdfjs;
}

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3]; // relative to fit-to-width

/**
 * PDF.js viewer: one page rendered to a canvas at fit-to-width × zoom (HiDPI aware). The PDF bytes are fetched once
 * through a short-lived signed URL (used immediately, never stored) and kept in memory for re-rendering and download.
 */
export function PdfViewer({ documentId, filename, pageCount, page, onPageChange, wide, onToggleWide }: {
  documentId: string;
  filename: string;
  pageCount: number;
  page: number;
  onPageChange: (p: number) => void;
  wide?: boolean;
  onToggleWide?: () => void;
}) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const task = useRef<PDFDocumentLoadingTask | null>(null);
  const bytes = useRef<Uint8Array | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [width, setWidth] = useState(0);
  const [rendering, setRendering] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const pages = doc?.numPages ?? pageCount;

  const load = useCallback(async () => {
    setError(null);
    setDoc(null);
    try {
      const [lib, link] = await Promise.all([loadPdfJs(), api.documentFileUrl(documentId)]);
      const res = await fetch(link.url, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = new Uint8Array(await res.arrayBuffer());
      bytes.current = data;
      // pdf.js transfers the buffer to its worker: give it a copy so the original stays available for download
      void task.current?.destroy();
      task.current = lib.getDocument({ data: data.slice() });
      setDoc(await task.current.promise);
    } catch {
      setError("The document could not be loaded. It may have been deleted, or your session has ended.");
    }
  }, [documentId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial document load
    void load();
  }, [load]);

  // release the document and its worker resources when the viewer goes away
  useEffect(() => () => void task.current?.destroy(), []);

  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!doc || !width || !canvas.current) return;
    let cancelled = false;
    let task: { cancel: () => void; promise: Promise<void> } | null = null;
    setRendering(true);
    (async () => {
      const p = await doc.getPage(Math.min(Math.max(1, page), doc.numPages));
      if (cancelled) return;
      const base = p.getViewport({ scale: 1 });
      const viewport = p.getViewport({ scale: ((width - 24) / base.width) * zoom });
      const dpr = window.devicePixelRatio || 1;
      const c = canvas.current!;
      c.width = Math.floor(viewport.width * dpr);
      c.height = Math.floor(viewport.height * dpr);
      c.style.width = `${Math.floor(viewport.width)}px`;
      c.style.height = `${Math.floor(viewport.height)}px`;
      task = p.render({ canvas: c, viewport, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined });
      try {
        await task.promise;
      } catch {
        // cancelled by a newer render
      }
      p.cleanup(); // free the page's decoded resources once drawn
      if (!cancelled) setRendering(false);
    })();
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [doc, page, zoom, width]);

  function download() {
    if (!bytes.current) return;
    const url = URL.createObjectURL(new Blob([bytes.current.slice()], { type: "application/pdf" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: filename || "policy.pdf" });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const go = (p: number) => onPageChange(Math.min(Math.max(1, p), pages));
  const zi = ZOOMS.indexOf(zoom);

  return (
    <div className="flex h-full min-h-0 flex-col bg-card">
      <div className="flex flex-wrap items-center gap-1 border-b px-3 py-2">
        <Button variant="ghost" size="icon-sm" onClick={() => go(page - 1)} disabled={page <= 1} aria-label="Previous page">
          <ChevronLeft aria-hidden />
        </Button>
        <span className="px-1 text-xs tabular-nums text-muted-foreground" aria-live="polite">
          Page {page} of {pages}
        </span>
        <Button variant="ghost" size="icon-sm" onClick={() => go(page + 1)} disabled={page >= pages} aria-label="Next page">
          <ChevronRight aria-hidden />
        </Button>
        <span className="mx-2 h-4 w-px bg-border" aria-hidden />
        <Button variant="ghost" size="icon-sm" aria-label="Zoom out" disabled={zi <= 0} onClick={() => setZoom(ZOOMS[zi - 1])}>
          <Minus aria-hidden />
        </Button>
        <button type="button" onClick={() => setZoom(1)} className="w-20 text-center text-xs tabular-nums text-muted-foreground hover:text-primary"
          aria-label="Fit to width">
          {zoom === 1 ? "Fit width" : `${Math.round(zoom * 100)}%`}
        </button>
        <Button variant="ghost" size="icon-sm" aria-label="Zoom in" disabled={zi >= ZOOMS.length - 1} onClick={() => setZoom(ZOOMS[zi + 1])}>
          <Plus aria-hidden />
        </Button>
        <div className="ml-auto flex items-center gap-1">
          {onToggleWide && (
            <Button variant="ghost" size="sm" onClick={onToggleWide} aria-pressed={!!wide}
              aria-label={wide ? "Narrow the document panel" : "Widen the document panel"} className="hidden lg:inline-flex">
              {wide ? <Minimize2 aria-hidden /> : <Maximize2 aria-hidden />}
            </Button>
          )}
          <Button variant="ghost" size="sm" onClick={load} aria-label="Reload document">
            <RefreshCw aria-hidden />
          </Button>
          <Button variant="outline" size="sm" onClick={download} disabled={!doc}>
            <Download aria-hidden />
            Download
          </Button>
        </div>
      </div>
      <div ref={scroller} className="relative min-h-0 flex-1 overflow-auto bg-muted/40">
        {error ? (
          <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center" role="alert">
            <p className="max-w-xs text-sm text-muted-foreground">{error}</p>
            <Button variant="outline" size="sm" onClick={load}>
              <RefreshCw aria-hidden />
              Try again
            </Button>
          </div>
        ) : (
          <>
            <div className="flex min-w-fit justify-center p-3">
              <canvas ref={canvas} className="bg-white shadow-sm" aria-label={`Page ${page} of the policy PDF`} role="img" />
            </div>
            {(!doc || rendering) && (
              <div className="pointer-events-none absolute inset-0 flex items-start justify-center pt-10">
                <Loader2 className="size-5 animate-spin text-muted-foreground" aria-label="Loading page" />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
