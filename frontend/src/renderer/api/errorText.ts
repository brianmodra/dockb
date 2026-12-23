import { ApiError } from "./http";

/** The words for each error code, given what the server says after it. */
const TEXT_BY_CODE: Record<string, (rest: string) => string> = {
  export_refused: (message) => message,
  chapter_unreadable: (message) => message,
  duplicate_template_name: (name) => `There is already a template named "${name}"`,
  template_not_found: () => "The template no longer exists",
  document_not_found: () => "The document no longer exists",
  template_read_only: () => "The built-in template cannot be changed",
  export_service_unavailable: () => "The server cannot export",
};

/** A failure of an export request in words for the writer. */
export function errorText(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return error instanceof Error ? error.message : String(error);
  }
  const [code, ...rest] = error.detail.split(": ");
  return TEXT_BY_CODE[code]?.(rest.join(": ")) ?? error.detail;
}
