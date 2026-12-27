import { useEffect, useState } from "react";
import { api } from "../../app/api";
import type { Session } from "../../app/api";
import { errorMessage } from "../workflows/types";

export function HttpDestinations({ workspacePath, session }: { workspacePath: string; session: Session }) {
  const [hosts, setHosts] = useState<string[]>([]);
  const [error, setError] = useState("");
  const path = workspacePath + "/http-destinations";
  useEffect(() => {
    let active = true;
    api<string[]>(path).then((items) => { if (active) setHosts(items); })
      .catch((failure: unknown) => { if (active) setError(errorMessage(failure)); });
    return () => { active = false; };
  }, [path]);

  return <details>
    <summary>Approved HTTP destinations</summary>
    {error && <p className="notice" role="alert">{error}</p>}
    <ul className="connections-list">{hosts.map((host) => <li key={host}>
      <span>{host}</span>
      <button type="button" className="text-button" onClick={async () => {
        try {
          await api(path + "/" + encodeURIComponent(host), { method: "DELETE", csrf: session.csrf_token });
          setHosts((previous) => previous.filter((item) => item !== host));
        } catch (failure) { setError(errorMessage(failure)); }
      }}>Remove destination</button>
    </li>)}</ul>
    <form className="connection-form" onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const data = new FormData(form);
      setError("");
      try {
        const approved = await api<{ host: string }>(path, {
          method: "PUT", csrf: session.csrf_token, body: { host: data.get("host") },
        });
        setHosts((previous) => [...new Set([...previous, approved.host])].sort());
        form.reset();
      } catch (failure) { setError(errorMessage(failure)); }
    }}>
      <label>Domain<input name="host" required maxLength={253} placeholder="api.example.com" /></label>
      <button className="secondary">Approve domain</button>
    </form>
  </details>;
}
