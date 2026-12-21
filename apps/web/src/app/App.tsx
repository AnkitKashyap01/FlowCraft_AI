import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, api } from "./api";
import type { Member, Role, Session, Workspace } from "./api";
import { WorkflowPanel } from "../features/workflows/WorkflowPanel";
import { ApprovalInbox } from "../features/approvals/ApprovalInbox";
import { ConnectionsPanel } from "../features/connections/ConnectionsPanel";

const roles: Role[] = ["viewer", "editor", "owner"];
const workspacePath = (id: string) => "/workspaces/" + encodeURIComponent(id);

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : "Could not reach the FlowCraft API.";
}

export function App() {
  const [session, setSession] = useState<Session>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api<Session>("/auth/session")
      .then((value) => { if (active) setSession(value); })
      .catch((failure: unknown) => {
        if (active && !(failure instanceof ApiError && failure.status === 401)) {
          setError(message(failure));
        }
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  async function signOut() {
    if (!session) return;
    setError("");
    try {
      await api("/auth/session", { method: "DELETE", csrf: session.csrf_token });
      setSession(undefined);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) setSession(undefined);
      else setError(message(failure));
    }
  }
  return <div className="shell">
    <header className="topbar">
      <span className="wordmark"><span className="mark" aria-hidden="true"><i /><i /><i /></span>FlowCraft AI</span>
      {session && <div className="account"><span>{session.name}</span><button className="secondary" onClick={signOut}>Sign out</button></div>}
    </header>
    {error && <p className="notice" role="alert">{error}</p>}
    {loading ? <main className="page"><p role="status">Loading session…</p></main>
      : session ? <WorkspaceHome session={session} />
        : <SignIn onLogin={(value) => { setError(""); setSession(value); }} />}
  </div>;
}

function SignIn({ onLogin }: { onLogin: (session: Session) => void }) {
  const [registering, setRegistering] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const login = { email: String(form.get("email")), password: String(form.get("password")) };
    setError("");
    setBusy(true);
    try {
      if (registering) {
        await api("/auth/register", {
          method: "POST",
          body: { ...login, name: form.get("name"), workspace_name: form.get("workspace_name") },
        });
      }
      onLogin(await api<Session>("/auth/login", { method: "POST", body: login }));
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }
  return <main className="auth">
    <section className="card auth-card">
      <h1>{registering ? "Create a workspace" : "Sign in"}</h1>
      {error && <p className="notice" role="alert">{error}</p>}
      <form onSubmit={submit} className="stack">
        {registering && <>
          <label>Your name<input name="name" autoComplete="name" maxLength={120} required /></label>
          <label>Workspace name<input name="workspace_name" maxLength={120} required /></label>
        </>}
        <label>Email<input type="email" name="email" autoComplete="email" required /></label>
        <label>Password<input type="password" name="password" required maxLength={256}
          minLength={registering ? 12 : 1} autoComplete={registering ? "new-password" : "current-password"} /></label>
        <button disabled={busy}>{registering ? "Create workspace" : "Sign in"}</button>
      </form>
      <button className="text-button" disabled={busy} onClick={() => { setRegistering(!registering); setError(""); }}>
        {registering ? "Back to sign in" : "Create a workspace"}
      </button>
    </section>
  </main>;
}

function WorkspaceHome({ session }: { session: Session }) {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const selected = workspaces.find((workspace) => workspace.id === selectedId);
  useEffect(() => {
    let active = true;
    api<Workspace[]>("/workspaces").then((rows) => {
      if (!active) return;
      setWorkspaces(rows);
      const preferred = new URLSearchParams(window.location.search).get("workspace");
      setSelectedId(rows.find((row) => row.id === preferred)?.id ?? rows[0]?.id ?? "");
    }).catch((failure: unknown) => {
      if (active) setError(message(failure));
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  return <main className="page workspace-page">
    <h1>Workspaces</h1>
    {error && <p className="notice" role="alert">{error}</p>}
    {loading && <p role="status">Loading workspaces…</p>}
    {!loading && !error && !workspaces.length && <p>You have no workspace access.</p>}
    {selected && <>
      <label className="workspace-select">Workspace
        <select value={selectedId} onChange={(event) => setSelectedId(event.target.value)}>
          {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
        </select>
      </label>
      <section className="card workspace-card">
        <div className="section-heading"><h2>{selected.name}</h2><span className="role">{selected.role}</span></div>
        {selected.role === "owner" && <Members key={selected.id} session={session} workspace={selected} />}
      </section>
      <ConnectionsPanel key={"connections:" + selected.id} session={session} workspace={selected} />
      <ApprovalInbox key={"approvals:" + selected.id} session={session} workspace={selected} />
      <WorkflowPanel key={selected.id} session={session} workspace={selected} />
    </>}
  </main>;
}

function Members({ session, workspace }: { session: Session; workspace: Workspace }) {
  const [members, setMembers] = useState<Member[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const path = workspacePath(workspace.id) + "/members";
  useEffect(() => {
    let active = true;
    api<Member[]>(path).then((rows) => { if (active) setMembers(rows); })
      .catch((failure: unknown) => { if (active) setError(message(failure)); });
    return () => { active = false; };
  }, [path]);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const target = event.currentTarget;
    const form = new FormData(target);
    setBusy(true);
    setError("");
    try {
      await api(path, { method: "PUT", csrf: session.csrf_token, body: {
        email: form.get("email"), role: form.get("role"),
      } });
      setMembers(await api<Member[]>(path));
      target.reset();
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }
  async function remove(member: Member) {
    setBusy(true);
    setError("");
    try {
      await api(path + "/" + encodeURIComponent(member.user_id), { method: "DELETE", csrf: session.csrf_token });
      setMembers((rows) => rows.filter((row) => row.user_id !== member.user_id));
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }
  return <div className="member-panel">
    <h3>Members</h3>
    {error && <p className="notice" role="alert">{error}</p>}
    <ul className="members">
      {members.map((member) => <li key={member.user_id}>
        <div><strong>{member.name}</strong><span>{member.email}</span></div>
        <span className="role">{member.role}</span>
        {member.user_id !== session.user_id && <button className="secondary" disabled={busy} onClick={() => remove(member)}>Remove</button>}
      </li>)}
    </ul>
    <form className="member-form" onSubmit={save}>
      <label>Member email<input name="email" type="email" required placeholder="name@example.com" /></label>
      <label>Role<select name="role">{roles.map((role) => <option key={role}>{role}</option>)}</select></label>
      <button disabled={busy}>Save member</button>
    </form>
  </div>;
}
