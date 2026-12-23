import type { NamedFile } from "./api/http";

/** Hand *file* to the browser as a download. Electron asks where to save it. */
export function saveFile({ name, content }: NamedFile): void {
  const url = URL.createObjectURL(content);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  // The browser reads the URL after the click has been handled, so it cannot be revoked at once.
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
