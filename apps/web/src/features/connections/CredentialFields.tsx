import { useState } from "react";

export const providers = {
  google: "Google", microsoft: "Microsoft", slack: "Slack", notion: "Notion",
  github: "GitHub", jira: "Jira Cloud", trello: "Trello", discord_webhook: "Discord",
  http: "HTTP", smtp: "SMTP",
} as const;

export type Provider = keyof typeof providers;
export const oauthProvider = (provider: string) => provider === "google" || provider === "microsoft";

const credentials: Record<string, string[]> = {
  slack: ["token"], notion: ["token"], github: ["token"], jira: ["site", "email", "token"],
  trello: ["api_key", "token"], discord_webhook: ["url"],
  smtp: ["host", "port", "username", "password", "from_address"],
};
const httpFields: Record<string, string[]> = {
  basic: ["username", "password"], bearer: ["token"], api_key: ["header", "api_key"],
  oauth2: ["token_url", "client_id", "client_secret", "scope"],
};
const labels: Record<string, string> = {
  token: "Access token", api_key: "API key", url: "Webhook URL", site: "Atlassian domain",
  email: "Atlassian email", from_address: "From address", host: "SMTP host",
  port: "TLS port", header: "API key header", token_url: "Token endpoint", test_url: "Test endpoint",
  client_id: "Client ID", client_secret: "Client secret", username: "Username",
  password: "Password", scope: "Scope",
};

export function readCredentials(data: FormData) {
  return Object.fromEntries([...data.entries()]
    .filter(([name, value]) => name.startsWith("credential_") && typeof value === "string" && value)
    .map(([name, value]) => [name.slice("credential_".length), value]));
}

export function CredentialFields({ provider }: { provider: Provider }) {
  const [mode, setMode] = useState("bearer");
  if (oauthProvider(provider)) return null;
  const fields = provider === "http" ? [...httpFields[mode], "test_url"] : credentials[provider] ?? [];
  return <>
    {provider === "http" && <label>Authentication
      <select name="credential_auth" value={mode} onChange={(event) => setMode(event.target.value)}>
        <option value="bearer">Bearer token</option><option value="basic">Basic</option>
        <option value="api_key">API key</option><option value="oauth2">OAuth2 client credentials</option>
      </select>
    </label>}
    {fields.map((key) => key === "port" ? <label key={key}>TLS port
      <select name="credential_port"><option value="465">465</option><option value="587">587</option></select>
    </label> : <label key={key}>{labels[key]}
      <input name={"credential_" + key} required={!["scope", "test_url"].includes(key)}
        type={["token", "api_key", "url", "password", "client_secret"].includes(key) ? "password" : "text"}
        autoComplete="off" />
    </label>)}
  </>;
}
