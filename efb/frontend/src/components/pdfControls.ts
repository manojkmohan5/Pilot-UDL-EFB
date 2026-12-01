/**
 * Helpers for the PDF view's controls: zoom steps and "Find in PDF".
 *
 * Find reads the text layer of every page once per opened PDF and keeps it,
 * so a second search in the same manual is instant. It is plain text
 * matching (case-insensitive, whitespace-tolerant), not the search index.
 */
import type { PDFDocumentProxy } from "pdfjs-dist/legacy/build/pdf.mjs";

export const ZOOM_MIN = 0.5;
export const ZOOM_MAX = 3;
const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3];

/** The next zoom step up (direction 1) or down (-1) from any zoom value. */
export function nextZoom(current: number, direction: 1 | -1): number {
  if (direction === 1) return ZOOM_STEPS.find((step) => step > current + 0.001) ?? ZOOM_MAX;
  return [...ZOOM_STEPS].reverse().find((step) => step < current - 0.001) ?? ZOOM_MIN;
}

export interface PdfFindHit {
  page: number;
  snippet: string;
}

export interface PageTextSource {
  numPages: number;
  getPage(pageNumber: number): Promise<{ getTextContent(): Promise<{ items: unknown[] }> }>;
}

const pageTexts = new WeakMap<object, Promise<string>[]>();

function normalize(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

function pageText(pdf: PageTextSource, page: number): Promise<string> {
  let cached = pageTexts.get(pdf);
  if (!cached) {
    cached = [];
    pageTexts.set(pdf, cached);
  }
  cached[page] ??= pdf
    .getPage(page)
    .then((loaded) => loaded.getTextContent())
    .then((content) =>
      normalize(
        content.items
          .map((item) => (item && typeof item === "object" && "str" in item ? String((item as { str: string }).str) : ""))
          .join(" "),
      ),
    );
  return cached[page];
}

export function snippetAround(text: string, index: number, length: number, context = 60): string {
  const start = Math.max(0, index - context);
  const end = Math.min(text.length, index + length + context);
  return `${start > 0 ? "…" : ""}${text.slice(start, end)}${end < text.length ? "…" : ""}`;
}

/** Every page whose text contains ``term``, in page order. */
export async function findInPdf(
  pdf: PageTextSource | PDFDocumentProxy,
  term: string,
  onProgress?: (pagesDone: number) => void,
): Promise<PdfFindHit[]> {
  const needle = normalize(term).toLowerCase();
  if (!needle) return [];
  const source = pdf as PageTextSource;
  const hits: PdfFindHit[] = [];
  const BATCH = 25;
  for (let first = 1; first <= source.numPages; first += BATCH) {
    const numbers = Array.from({ length: Math.min(BATCH, source.numPages - first + 1) }, (_, i) => first + i);
    const texts = await Promise.all(numbers.map((page) => pageText(source, page)));
    texts.forEach((text, i) => {
      const index = text.toLowerCase().indexOf(needle);
      if (index >= 0) hits.push({ page: numbers[i], snippet: snippetAround(text, index, needle.length) });
    });
    onProgress?.(numbers[numbers.length - 1]);
  }
  return hits;
}
