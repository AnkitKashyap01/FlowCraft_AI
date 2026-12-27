import { Component, useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { ApiError, api } from "./api";
import type { Member, Role, Session, Workspace } from "./api";
import { WorkflowPanel } from "../features/workflows/WorkflowPanel";
import { ApprovalInbox } from "../features/approvals/ApprovalInbox";
import { ConnectionsPanel } from "../features/connections/ConnectionsPanel";
import { WorkspaceRuns, WorkspaceVariables } from "./WorkspaceViews";
import { Icon, useTheme } from "./ui";
import type { IconName, Theme } from "./ui";

const roles: Role[] = ["viewer", "editor", "owner"];
const workspacePath = (id: string) => "/workspaces/" + encodeURIComponent(id);

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : "Could not reach the FlowCraft API.";
}

export class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <main className="page"><section className="card stack">
      <h1>Something went wrong</h1>
      <p>Reload FlowCraft to reopen your workspace.</p>
      <button onClick={() => window.location.reload()}>Reload FlowCraft</button>
    </section></main> : this.props.children;
  }
}

export function App() {
  const { theme, setTheme } = useTheme();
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
    {error && <p className="notice" role="alert">{error}</p>}
    {loading ? <main className="page"><p role="status">Loading session…</p></main>
      : session ? <WorkspaceHome session={session} theme={theme} onTheme={setTheme} onSignOut={signOut} />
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
    <section className="auth-art">
      <Brand />
      <div className="auth-art-copy"><h2>Build workflows.<br />Connect your work.</h2>
        <p>Design, test, and run automations in one workspace.</p></div>
      <div className="auth-flow" aria-hidden="true"><span><Icon name="bolt" size={26} /></span>
        <i /><span><Icon name="code" size={26} /></span><i /><span><Icon name="check" size={26} /></span></div>
    </section>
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

function Brand() {
  return <span className="wordmark"><span className="mark"><Icon name="flow" size={21} /></span><span>FlowCraft <b>AI</b></span></span>;
}

const sections = [
  ["overview", "Overview", "grid"], ["workflows", "Workflows", "flow"], ["templates", "Templates", "layers"],
  ["credentials", "Credentials", "key"], ["executions", "Executions", "clock"], ["approvals", "Approvals", "check"],
  ["variables", "Variables", "code"], ["settings", "Settings", "settings"],
] as const satisfies readonly (readonly [string, string, IconName])[];
type Section = typeof sections[number][0];
type View = Section | "not-found";

function requestedSection(): View {
  const value = window.location.hash.slice(2);
  if (sections.some(([id]) => id === value)) return value as Section;
  if (window.location.pathname !== "/" || window.location.hash) return "not-found";
  return new URLSearchParams(window.location.search).has("connection") ? "credentials" : "workflows";
}

function WorkspaceHome({ session, theme, onTheme, onSignOut }: {
  session: Session; theme: Theme; onTheme: (theme: Theme) => void; onSignOut: () => void;
}) {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [section, setSection] = useState(requestedSection);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("flowcraft.sidebar") === "collapsed");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editorNavExpanded, setEditorNavExpanded] = useState(false);
  const sidebarCollapsed = editorOpen ? !editorNavExpanded : collapsed;
  const [createRequest, setCreateRequest] = useState(0);
  const [viewVersion, setViewVersion] = useState(0);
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
  function mayLeave() {
    return window.dispatchEvent(new Event("flowcraft:leave-editor", { cancelable: true }));
  }
  function changeLocation(next: View, workspaceId = selectedId) {
    const url = new URL(window.location.href);
    url.pathname = "/";
    url.hash = "/" + next;
    url.searchParams.delete("workflow");
    if (workspaceId) url.searchParams.set("workspace", workspaceId);
    window.history.replaceState(null, "", url);
  }
  function navigate(next: Section) {
    if (!mayLeave()) return;
    changeLocation(next);
    setSection(next);
    setCreateRequest(0);
    setViewVersion((value) => value + 1);
    window.scrollTo(0, 0);
  }
  function toggleSidebar() {
    if (editorOpen) {
      setEditorNavExpanded(!editorNavExpanded);
      return;
    }
    localStorage.setItem("flowcraft.sidebar", collapsed ? "expanded" : "collapsed");
    setCollapsed(!collapsed);
  }
  return <div className={`workspace-shell ${sidebarCollapsed ? "sidebar-collapsed" : ""}`}>
    <aside className="workspace-nav">
      <div className="sidebar-brand"><Brand />
        <button className="icon-button text-button sidebar-toggle" onClick={toggleSidebar}
          aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"} title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}>
          <Icon name="panel" />
        </button>
      </div>
      {selected && selected.role !== "viewer" && <button className="sidebar-create" title="New workflow" aria-label="New workflow" onClick={() => {
        if (!mayLeave()) return;
        changeLocation("workflows");
        setSection("workflows");
        setCreateRequest((value) => value + 1);
      }}><Icon name="plus" /><span>New workflow</span></button>}
      <nav aria-label="Workspace navigation">
        {sections.filter(([id]) => selected?.role !== "viewer" || id !== "credentials").map(([id, label, icon]) =>
          <button type="button" key={id} className="nav-item" title={label} aria-label={label}
            aria-current={section === id ? "page" : undefined} onClick={() => {
              if (section !== id || new URLSearchParams(window.location.search).has("workflow")) navigate(id);
            }}>
            <Icon name={icon} /><span>{label}</span>
          </button>)}
      </nav>
      <div className="sidebar-foot">
        <div className="sidebar-user"><span className="avatar" aria-hidden="true">{session.name.slice(0, 1).toUpperCase()}</span>
          <div><strong>{session.name}</strong><small>{session.email}</small></div>
        </div>
        <button type="button" className="nav-item" title="Sign out" aria-label="Sign out" onClick={() => { if (mayLeave()) onSignOut(); }}>
          <Icon name="logout" /><span>Sign out</span>
        </button>
      </div>
    </aside>
    <div className="workspace-content">
      <header className="workspace-bar">
        <div className="workspace-identity"><span className="workspace-glyph"><Icon name="grid" size={16} /></span>
          {selected && <h2>{selected.name}</h2>}
          {workspaces.length > 1 && <select aria-label="Workspace" value={selectedId} onChange={(event) => {
            if (mayLeave()) {
              changeLocation(section, event.target.value);
              setCreateRequest(0);
              setSelectedId(event.target.value);
            }
          }}>{workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}</select>}
        </div>
        <div className="workspace-tools">
          {selected && <span className="role">{selected.role}</span>}
          <button className="icon-button text-button" aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title="Switch theme" onClick={() => onTheme(theme === "dark" ? "light" : "dark")}><Icon name="sun" /></button>
        </div>
      </header>
      <main className="workspace-main">
        {error && <p className="notice" role="alert">{error}</p>}
        {loading && <p role="status">Loading workspaces…</p>}
        {!loading && !error && !selected && <div className="card">You have no workspace access.</div>}
        {selected && <div key={selected.id}>
          {(section === "workflows" || section === "templates") && <WorkflowPanel key={section + viewVersion} session={session} workspace={selected}
            templates={section === "templates"} createRequest={createRequest} onEditorOpen={setEditorOpen} />}
          {(section === "overview" || section === "executions") && <WorkspaceRuns key={section} workspace={selected}
            session={session} overview={section === "overview"} onWorkflows={() => navigate("workflows")} />}
          {section === "credentials" && <><div className="page-heading"><h1>Credentials</h1>
            <p>Connect accounts and manage credentials for workflow steps.</p></div><ConnectionsPanel session={session} workspace={selected} expanded /></>}
          {section === "approvals" && <><div className="page-heading"><h1>Approvals</h1>
            <p>Review requests from workflows waiting for a decision.</p></div><ApprovalInbox session={session} workspace={selected} expanded /></>}
          {section === "variables" && <WorkspaceVariables workspace={selected} />}
          {section === "not-found" && <div className="card empty-state"><h1>Page not found</h1>
            <p>This link does not point to a FlowCraft workspace page.</p>
            <button onClick={() => navigate("workflows")}>Back to workflows</button>
          </div>}
          {section === "settings" && <><div className="page-heading"><h1>Settings</h1>
            <p>Manage workspace access and your preferences.</p></div>
            <section className="card settings-card"><h2>Appearance</h2>
              <label>Color theme<select value={theme} onChange={(event) => onTheme(event.target.value as Theme)}>
                <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
              </select></label>
            </section>
            {selected.role === "owner" && <section className="card settings-card"><Members session={session} workspace={selected} /></section>}
          </>}
        </div>}
      </main>
    </div>
  </div>;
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
