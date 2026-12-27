import type { components } from "../generated/api";

export type Session = components["schemas"]["SessionView"];
export type Workspace = components["schemas"]["WorkspaceView"];
export type Member = components["schemas"]["MemberView"];
export type Role = components["schemas"]["Role"];

const baseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000/api/v1";

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: object; csrf?: string } = {},
): Promise<T> {
  const headers = new Headers();
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.csrf) headers.set("X-CSRF-Token", options.csrf);
  const response = await fetch(baseUrl + path, {
    method: options.method ?? "GET",
    headers,
    credentials: "include",
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  if (!response.ok) {
    const details = await response.json().catch(() => null);
    throw new ApiError(response.status, details?.message ?? "The request could not be completed.");
  }
  return response.status === 204 ? undefined as T : response.json();
}
