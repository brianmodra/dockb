/** Resolve the API base the renderer talks to.
 *
 * A `VITE_API_BASE` build-time variable wins. Otherwise the relative `/api`:
 * the shell is served by the backend, so the renderer and the API share an
 * origin and a relative base stays correct wherever the backend is reached.
 */
export function apiBase(): string {
  const override = import.meta.env.VITE_API_BASE;
  if (override) {
    return override;
  }
  return "/api";
}
