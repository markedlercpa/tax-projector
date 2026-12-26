/** Client portal sign-in (no Microsoft account needed). The API sets an HttpOnly session
 * cookie; nothing about the session is readable from script. */

export interface SignInOptions {
  google: boolean;
  microsoft: boolean;
  email: boolean;
}

export interface ClientSession {
  email: string;
  name: string;
}

async function call<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const r = await fetch(`/api/portal/auth${path}`, {
    method,
    credentials: "same-origin",
    headers: {
      "X-Gameplan-Client": "1",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = (await r.json().catch(() => ({}))) as { detail?: unknown };
  if (!r.ok) {
    const msg =
      typeof data.detail === "string"
        ? data.detail
        : "Something went wrong. Try again.";
    throw Object.assign(new Error(msg), { status: r.status });
  }
  return data as T;
}

export const signInOptions = () => call<SignInOptions>("GET", "/options");
export const clientSession = () => call<ClientSession>("GET", "/session");
export const requestEmail = (email: string, kind: "link" | "code") =>
  call<{ sent: boolean }>("POST", "/email", { email, kind });
export const verifyCode = (email: string, code: string) =>
  call<{ ok: boolean }>("POST", "/code", { email, code });
export const verifyMagic = (token: string) =>
  call<{ ok: boolean }>("POST", "/magic", { token });
export const signOutClient = () => call<{ ok: boolean }>("POST", "/logout");
export const providerStart = (p: "google" | "microsoft") =>
  `/api/portal/auth/${p}/start`;
