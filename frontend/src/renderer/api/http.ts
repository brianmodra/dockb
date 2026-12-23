export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly detail: string,
  ) {
    super(detail);
    this.name = "ApiError";
  }
}

interface InvalidField {
  loc?: unknown[];
  msg?: unknown;
}

/** The server's list of invalid fields in words, such as "page margin left mm: Input should be less than 500". */
function invalidFieldsText(fields: InvalidField[]): string {
  return fields
    .map(({ loc = [], msg }) => {
      const place = loc.filter((part) => part !== "body" && part !== "settings").join(" ").replace(/_/g, " ");
      const message = String(msg).replace(/^Value error, /, "");
      return place === "" ? message : `${place}: ${message}`;
    })
    .join("; ");
}

async function parseError(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "detail" in body) {
      const { detail } = body as { detail: unknown };
      return Array.isArray(detail) ? invalidFieldsText(detail as InvalidField[]) : String(detail);
    }
  } catch {
    // non-JSON error body: fall back to the status text
  }
  return response.statusText || `HTTP ${response.status}`;
}

function defaultHeaders(init: RequestInit): HeadersInit {
  if (typeof FormData !== "undefined" && init.body instanceof FormData) {
    return init.headers ?? {};
  }
  return { "Content-Type": "application/json", ...(init.headers ?? {}) };
}

export type NetworkFailureHandler = (error: unknown) => void;

let networkFailureHandler: NetworkFailureHandler | null = null;

export function setNetworkFailureHandler(handler: NetworkFailureHandler | null): void {
  networkFailureHandler = handler;
}

export type UnauthorizedHandler = () => void;

let unauthorizedHandler: UnauthorizedHandler | null = null;

/**
 * Register what to do when a request outside the sign-in routes gets a 401: the
 * session has expired or been ended, and the writer must sign in again. The sign-in
 * routes answer 401 for a wrong password or for nobody signed in, which their own
 * callers handle, so they never reach this handler.
 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

function isSignInRoute(url: string): boolean {
  return new URL(url, "http://localhost").pathname.startsWith("/api/auth/");
}

export async function request<T>(
  url: string,
  init: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: defaultHeaders(init),
    });
  } catch (error) {
    networkFailureHandler?.(error);
    throw error;
  }
  if (!response.ok) {
    const failure = new ApiError(response.status, await parseError(response));
    if (response.status === 401 && !isSignInRoute(url)) {
      unauthorizedHandler?.();
    }
    throw failure;
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}