import { InteractionRequiredAuthError } from "@azure/msal-browser";
import { apiScope, getMsal } from "./msal";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public details: string[] = [],
  ) {
    super(message);
  }
}

/** Staff (and Entra guests) send a Microsoft bearer token. Clients signed in on the client
 * page have no Microsoft account here: their session is an HttpOnly cookie, and every request
 * carries the X-Gameplan-Client header the API requires for cookie sessions. */
async function authHeaders(): Promise<Record<string, string>> {
  const t = await token();
  return t ? { Authorization: `Bearer ${t}` } : { "X-Gameplan-Client": "1" };
}

async function token(): Promise<string | null> {
  const msal = getMsal();
  const account = msal.getActiveAccount() ?? msal.getAllAccounts()[0];
  if (!account) return null;
  try {
    const r = await msal.acquireTokenSilent({ scopes: [apiScope], account });
    return r.accessToken;
  } catch (e) {
    if (e instanceof InteractionRequiredAuthError) {
      await msal.acquireTokenRedirect({ scopes: [apiScope], account });
    }
    throw e;
  }
}

async function request(
  method: string,
  path: string,
  body?: unknown,
): Promise<Response> {
  const headers: Record<string, string> = await authHeaders();
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(`/api${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    let details: string[] = [];
    try {
      const j = (await r.json()) as { detail?: unknown };
      if (typeof j.detail === "string") msg = j.detail;
      else if (Array.isArray(j.detail))
        msg = j.detail.map((d: { msg?: string }) => d.msg).join("; ");
      else if (j.detail && typeof j.detail === "object") {
        const d = j.detail as { message?: string; errors?: unknown };
        if (d.message) msg = d.message;
        if (Array.isArray(d.errors)) details = d.errors.map(String);
      }
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, msg, details);
  }
  return r;
}

export async function api<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const r = await request(method, path, body);
  if (r.status === 204) return undefined as T;
  return (await r.json()) as T;
}

export const get = <T>(path: string) => api<T>("GET", path);
export const post = <T>(path: string, body?: unknown) =>
  api<T>("POST", path, body ?? {});
export const put = <T>(path: string, body: unknown) =>
  api<T>("PUT", path, body);
export const patch = <T>(path: string, body: unknown) =>
  api<T>("PATCH", path, body);
export const del = (path: string) => api<void>("DELETE", path);

export async function download(
  path: string,
  fallbackName: string,
): Promise<void> {
  const r = await request("GET", path);
  const blob = await r.blob();
  const disp = r.headers.get("Content-Disposition") ?? "";
  const m = /filename="([^"]+)"/.exec(disp);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = m?.[1] ?? fallbackName;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** Send a file as the raw request body (no multipart); the name goes in the query string. */
export async function upload<T>(
  path: string,
  file: File,
  method: "POST" | "PUT" = "POST",
): Promise<T> {
  const sep = path.includes("?") ? "&" : "?";
  const r = await fetch(
    `/api${path}${sep}name=${encodeURIComponent(file.name)}`,
    {
      method,
      headers: {
        ...(await authHeaders()),
        "Content-Type": file.type || "application/octet-stream",
      },
      body: file,
    },
  );
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const j = (await r.json()) as { detail?: unknown };
      if (typeof j.detail === "string") msg = j.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, msg);
  }
  return (await r.json()) as T;
}

/** GET a text response (for example a printable HTML report). */
export async function getText(path: string): Promise<string> {
  const r = await request("GET", path);
  return r.text();
}
