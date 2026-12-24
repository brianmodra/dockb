import { afterAll, vi } from "vitest";

const PROSEMIRROR_FLUSH_MS = 20;

// ProseMirror reads the document up to 20 ms after an edit, so the jsdom environment must outlive that timer.
afterAll(async () => {
  vi.useRealTimers();
  await new Promise((resolve) => setTimeout(resolve, PROSEMIRROR_FLUSH_MS * 2));
});
