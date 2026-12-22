import {
  PublicClientApplication,
  type Configuration,
} from "@azure/msal-browser";

export const apiScope = process.env.NEXT_PUBLIC_API_SCOPE ?? "";

const config: Configuration = {
  auth: {
    clientId: process.env.NEXT_PUBLIC_ENTRA_CLIENT_ID ?? "",
    authority: `https://login.microsoftonline.com/${process.env.NEXT_PUBLIC_ENTRA_TENANT_ID ?? "common"}`,
    redirectUri:
      typeof window !== "undefined" ? window.location.origin : undefined,
    postLogoutRedirectUri:
      typeof window !== "undefined" ? window.location.origin : undefined,
  },
  cache: { cacheLocation: "sessionStorage" },
};

export const msalConfigured = Boolean(
  process.env.NEXT_PUBLIC_ENTRA_CLIENT_ID &&
  process.env.NEXT_PUBLIC_ENTRA_TENANT_ID &&
  apiScope,
);

let instance: PublicClientApplication | null = null;

export function getMsal(): PublicClientApplication {
  if (!instance) instance = new PublicClientApplication(config);
  return instance;
}
