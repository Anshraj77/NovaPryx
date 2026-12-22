export const roles = ["Admin", "Manager", "Operator", "Viewer"] as const;
export type Role = typeof roles[number];
export type Workspace = { id: string; name: string; role: Role };
export type Member = { id: string; email: string; role: Role };
export type Session = { id: string; email: string; csrf_token: string; workspaces: Workspace[] };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: object; csrf?: string; signal?: AbortSignal } = {},
): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.csrf) headers.set("X-CSRF-Token", options.csrf);
  const result = await fetch(`/api/v1${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body ? JSON.stringify(options.body) : undefined,
    signal: options.signal,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!result.ok) {
    const error = await result.json().catch(() => null);
    const message = typeof error?.detail === "string" ? error.detail : "The service is unavailable.";
    throw new ApiError(result.status, message);
  }
  return (result.status === 204 ? undefined : await result.json()) as T;
}
