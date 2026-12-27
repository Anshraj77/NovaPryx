"use client";

import Link from "next/link";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, api, type Member, type Role, roles, type Session, type Workspace } from "./api-client";
import { Providers } from "./providers";
import { Workflows } from "./workflows";
import { Leads } from "./leads";
import { Support } from "./support";
import { Overview } from "./overview";
import { Assistant } from "./assistant";
import { CommandPalette, type CommandItem } from "./command-palette";

type MemberList = { workspaceId: string; rows: Member[]; error?: string; more?: boolean };
type Invitation = { token: string; expires_at: string };

const workspaceSections = [
  { id: "overview", label: "Overview" },
  { id: "leads", label: "Leads" },
  { id: "workflows", label: "Workflows" },
  { id: "assistant", label: "Assistant" },
  { id: "providers", label: "Providers" },
  { id: "support", label: "Support" },
  { id: "team", label: "Team" },
] as const;
type WorkspaceSection = (typeof workspaceSections)[number]["id"];

function WorkspaceNavigation({ className, section, select }: {
  className: string; section: WorkspaceSection; select: (section: WorkspaceSection) => void;
}) {
  return <nav aria-label="Workspace settings" className={className}>
    {workspaceSections.map(({ id, label }) => <button key={id} type="button"
      aria-pressed={section === id} onClick={() => select(id)}>{label}</button>)}
  </nav>;
}

function formData(event: FormEvent<HTMLFormElement>) {
  event.preventDefault();
  return new FormData(event.currentTarget);
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "The request failed. Try again.";
}

function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true">N</span>NovaPryx</div>;
}

function RoleSelect({ initial = "Viewer", label = "Role" }: { initial?: Role; label?: string }) {
  return <select aria-label={label} name="role" defaultValue={initial}>
    {roles.map((role) => <option key={role}>{role}</option>)}
  </select>;
}

function MemberRoleForm({ member, busy, save }: {
  member: Member; busy: boolean; save: (role: Role) => void;
}) {
  const [role, setRole] = useState(member.role);
  return <form className="inline" onSubmit={(event) => {
    event.preventDefault();
    if (role !== member.role) save(role);
  }}>
    <select aria-label={`Role for ${member.email}`} value={role} onChange={(event) => {
      const next = roles.find((option) => option === event.target.value);
      if (next) setRole(next);
    }}>
      {roles.map((option) => <option key={option}>{option}</option>)}
    </select>
    <button disabled={busy || role === member.role} aria-label={`Save role for ${member.email}`}>Save</button>
  </form>;
}

export function WorkspaceApp() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [invitationToken, setInvitationToken] = useState("");
  const [selection, setSelection] = useState("");
  const [members, setMembers] = useState<MemberList | null>(null);
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [section, setSection] = useState<WorkspaceSection>("overview");
  const [theme, setTheme] = useState<"midnight" | "light" | "aurora" | "sketchbook" | "oni">(() => {
    if (typeof window === "undefined") return "midnight";
    const saved = window.localStorage.getItem("novapryx_theme");
    return saved === "light" || saved === "aurora" || saved === "sketchbook" || saved === "oni"
      ? saved
      : "midnight";
  });
  const [deleteConfirm, setDeleteConfirm] = useState("");
  const [leadRun, setLeadRun] = useState<{ workspaceId: string; id: string } | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const menuToggle = useRef<HTMLButtonElement>(null);
  const mainContent = useRef<HTMLElement>(null);
  const deleteInputRef = useRef<HTMLInputElement>(null);

  const workspace = session?.workspaces.find((item) => item.id === selection)
    ?? session?.workspaces[0];
  const workspaceId = workspace?.id;
  const currentMembers = members?.workspaceId === workspaceId ? members : null;
  const acceptingInvitation = Boolean(invitationToken);

  function closeMenuAfterSelection() {
    if (!menuOpen) return;
    setMenuOpen(false);
    requestAnimationFrame(() => mainContent.current?.focus());
  }

  function selectSection(next: WorkspaceSection) {
    if (next === "workflows") setLeadRun(null);
    setSection(next);
    closeMenuAfterSelection();
  }

  function openDeleteWorkspace() {
    setSection("team");
    if (menuOpen) setMenuOpen(false);
    window.setTimeout(() => {
      deleteInputRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      deleteInputRef.current?.focus();
    }, 60);
  }

  function selectWorkspace(id: string) {
    setSelection(id);
    setInvitation(null);
    setError("");
    setStatus("");
    closeMenuAfterSelection();
  }

  useEffect(() => {
    document.documentElement.dataset.theme = theme === "midnight" ? "" : theme;
  }, [theme]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function changeTheme(next: "midnight" | "light" | "aurora" | "sketchbook" | "oni") {
    setTheme(next);
    window.localStorage.setItem("novapryx_theme", next);
  }

  function cycleTheme() {
    const order = ["midnight", "light", "aurora", "sketchbook", "oni"] as const;
    changeTheme(order[(order.indexOf(theme) + 1) % order.length]);
  }

  useEffect(() => {
    if (!menuOpen) return;
    function closeOnEscape(event: KeyboardEvent) {
      if (event.defaultPrevented || event.key !== "Escape" || !menuToggle.current?.getClientRects().length) return;
      setMenuOpen(false);
      menuToggle.current.focus();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [menuOpen]);

  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("invite");
    const handleHash = () => {
      setInvitationToken(new URLSearchParams(window.location.hash.slice(1)).get("invite") ?? "");
      setError("");
    };
    window.addEventListener("hashchange", handleHash);
    const controller = new AbortController();
    api<Session>("/auth/session", { signal: controller.signal })
      .then((next) => {
        if (token) setInvitationToken(token);
        setSession(next);
      })
      .catch((failure) => {
        if (controller.signal.aborted) return;
        if (token) setInvitationToken(token);
        if (!(failure instanceof ApiError && failure.status === 401)) setError(errorText(failure));
        setSession(null);
      });
    return () => {
      controller.abort();
      window.removeEventListener("hashchange", handleHash);
    };
  }, []);

  useEffect(() => {
    if (!workspaceId) return;
    const controller = new AbortController();
    api<Member[]>(`/workspaces/${workspaceId}/members`, { signal: controller.signal })
      .then((rows) => setMembers({ workspaceId, rows, more: rows.length === 100 }))
      .catch((failure) => {
        if (!controller.signal.aborted) setMembers({ workspaceId, rows: [], error: errorText(failure) });
      });
    return () => controller.abort();
  }, [workspaceId]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await action();
    } catch (failure) {
      setError(errorText(failure));
      if (failure instanceof ApiError && failure.status === 401 && !acceptingInvitation) {
        setSession(null);
      }
    } finally {
      setBusy(false);
    }
  }

  function clearInvitation() {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    setInvitationToken("");
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    const data = formData(event);
    await run(async () => {
      const { csrf_token } = await api<{ csrf_token: string }>("/auth/csrf");
      const password = String(data.get("password"));
      const next = await api<Session>(acceptingInvitation ? "/auth/accept-invitation" : "/auth/login", {
        method: "POST",
        csrf: csrf_token,
        body: acceptingInvitation
          ? { token: invitationToken, password }
          : { email: String(data.get("email")), password },
      });
      if (acceptingInvitation) clearInvitation();
      setSession(next);
      setSelection("");
      setInvitation(null);
    });
  }

  async function addWorkspace(event: FormEvent<HTMLFormElement>) {
    const form = event.currentTarget;
    const data = formData(event);
    if (!session) return;
    await run(async () => {
      const next = await api<Workspace>("/workspaces", {
        method: "POST", csrf: session.csrf_token, body: { name: String(data.get("name")) },
      });
      setSession({ ...session, workspaces: [...session.workspaces, next] });
      setSelection(next.id);
      setInvitation(null);
      form.reset();
      setStatus("Workspace created.");
      closeMenuAfterSelection();
    });
  }

  async function issueInvitation(event: FormEvent<HTMLFormElement>) {
    const form = event.currentTarget;
    const data = formData(event);
    if (!workspace || !session) return;
    await run(async () => {
      const next = await api<Invitation>(`/workspaces/${workspace.id}/invitations`, {
        method: "POST", csrf: session.csrf_token,
        body: { email: String(data.get("email")), role: String(data.get("role")) },
      });
      setInvitation(next);
      form.reset();
      setStatus("Invite link created.");
    });
  }

  async function changeMember(member: Member, nextRole?: string) {
    if (!workspace || !session) return;
    if (nextRole === undefined && !window.confirm(`Remove ${member.email} from this workspace?`)) return;
    await run(async () => {
      const path = `/workspaces/${workspace.id}/members`;
      await api<Member | undefined>(`${path}/${member.id}`, {
        method: nextRole === undefined ? "DELETE" : "PATCH",
        csrf: session.csrf_token,
        body: nextRole === undefined ? undefined : { role: nextRole },
      });
      if (member.id === session.id) setSession(await api<Session>("/auth/session"));
      if (member.id !== session.id || nextRole !== undefined) {
        const rows = await api<Member[]>(path);
        setMembers({ workspaceId: workspace.id, rows, more: rows.length === 100 });
      } else {
        setInvitation(null);
      }
      setStatus(nextRole === undefined ? "Member removed." : "Role updated.");
    });
  }

  async function loadMore() {
    if (!workspace || !currentMembers?.rows.length) return;
    const after = currentMembers.rows.at(-1)?.id;
    await run(async () => {
      const rows = await api<Member[]>(`/workspaces/${workspace.id}/members?after=${after}`);
      setMembers({ workspaceId: workspace.id, rows: [...currentMembers.rows, ...rows], more: rows.length === 100 });
    });
  }

  async function signOut() {
    if (!session) return;
    await run(async () => {
      await api("/auth/logout", { method: "POST", csrf: session.csrf_token });
      setSession(null);
      setMembers(null);
      setInvitation(null);
      setMenuOpen(false);
    });
  }

  if (session === undefined || !session || acceptingInvitation) {
    return <main className={`auth-shell${acceptingInvitation ? "" : " auth-shell-with-intro"}`}>
      {!acceptingInvitation && <div className="auth-intro">
        <div className="auth-art" aria-hidden="true">
          <div className="auth-orbit auth-orbit-outer" />
          <div className="auth-orbit auth-orbit-inner" />
          <div className="auth-core" />
        </div>
        <div className="auth-intro-copy">
          <p className="auth-intro-title">Leads, workflows, and support in one workspace.</p>
          <p>Qualify opportunities, review automated actions, and track how issues get resolved.</p>
        </div>
      </div>}
      <div className="auth-panel">
        <Brand />
        {session === undefined ? <p role="status">Checking your session…</p> : <>
          <h1>{acceptingInvitation ? "Join a workspace" : "Sign in"}</h1>
          {acceptingInvitation && <p>Use your existing password or choose a new password of at least 12 characters.</p>}
          {error && <p className="error" role="alert">{error}</p>}
          <form className="stack" onSubmit={signIn}>
            {!acceptingInvitation && <label>Work email<input name="email" type="email" autoComplete="username" required maxLength={254} /></label>}
            <label>Password<input name="password" type="password" autoComplete={acceptingInvitation ? "off" : "current-password"} required maxLength={256} /></label>
            <button className="primary" disabled={busy}>
              {busy ? "Submitting…" : acceptingInvitation ? "Accept invitation" : "Sign in"}
            </button>
            {acceptingInvitation && <button type="button" disabled={busy} onClick={() => { clearInvitation(); setError(""); }}>
              {session ? "Back to workspaces" : "Back to sign in"}
            </button>}
          </form>
        </>}
        {!acceptingInvitation && <Link className="text-link auth-demo-link" href="/demo">
          Explore the demo <span aria-hidden="true">↗</span>
        </Link>}
      </div>
    </main>;
  }

  const admin = workspace?.role === "Admin";
  const inviteLink = invitation ? `${window.location.origin}/#invite=${invitation.token}` : "";
  const commandItems: CommandItem[] = [
    ...workspaceSections.map((item) => ({
      id: `nav-${item.id}`,
      label: `Go to ${item.label}`,
      hint: "Section",
      action: () => selectSection(item.id),
    })),
    {
      id: "action-theme",
      label: "Cycle theme (Midnight / Daylight / Aurora)",
      hint: `Current: ${theme}`,
      action: cycleTheme,
    },
    ...(workspace?.role === "Admin"
      ? [{
          id: "action-delete-ws",
          label: `Remove workspace (${workspace.name})`,
          hint: "Team / Danger zone",
          action: openDeleteWorkspace,
        }]
      : []),
    ...(session.workspaces.length > 1
      ? session.workspaces.map((item) => ({
          id: `ws-${item.id}`,
          label: `Switch workspace: ${item.name}`,
          hint: item.role,
          action: () => selectWorkspace(item.id),
        }))
      : []),
  ];

  return <div className="workspace-shell">
    <aside className="sidebar">
      <div className="sidebar-header">
        <Brand />
        <button className="menu-toggle" type="button" ref={menuToggle}
          aria-label="Navigation menu" aria-expanded={menuOpen} aria-controls="workspace-navigation"
          onClick={() => setMenuOpen((open) => !open)}>
          <span aria-hidden="true" className="menu-icon"><span /><span /><span /></span>
        </button>
      </div>
      <div className="sidebar-body" id="workspace-navigation" data-open={menuOpen}>
        {workspace && <WorkspaceNavigation className="inline mobile-sections" section={section} select={selectSection} />}
        <nav aria-label="Workspaces">
          <h2>Workspaces</h2>
          {session.workspaces.map((item) => <button
            key={item.id} type="button" className="workspace-choice"
            aria-current={item.id === workspaceId ? "page" : undefined}
            disabled={busy} onClick={() => selectWorkspace(item.id)}>
            <span>{item.name}</span><small>{item.role}</small>
          </button>)}
        </nav>
        <form className="stack workspace-form" onSubmit={addWorkspace}>
          <label>Workspace name<input name="name" required maxLength={80} /></label>
          <button type="submit" disabled={busy}>Create workspace</button>
        </form>
        {admin && workspace && <button
          type="button"
          className="quiet"
          style={{ marginTop: ".6rem", width: "100%" }}
          onClick={openDeleteWorkspace}
        >
          Remove workspace…
        </button>}
      </div>
    </aside>
    <main className="content" ref={mainContent} tabIndex={-1}>
      <header className="account-bar">
        <span>{session.email}</span>
        <button type="button" onClick={() => setPaletteOpen(true)} aria-label="Open quick command palette">
          Quick jump (Ctrl+K)
        </button>
        <select
          aria-label="Color theme"
          value={theme}
          onChange={(event) => changeTheme(event.target.value as "midnight" | "light" | "aurora" | "sketchbook" | "oni")}
          style={{ width: "auto" }}
        >
          <option value="midnight">Theme: Midnight</option>
          <option value="light">Theme: Daylight</option>
          <option value="aurora">Theme: Aurora</option>
          <option value="sketchbook">Theme: Sketchbook</option>
          <option value="oni">Theme: Oni Garden</option>
        </select>
        <button type="button" disabled={busy} onClick={signOut}>Sign out</button>
      </header>
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} items={commandItems} />
      <div className="page-body">
        <div className="page-title workspace-heading">
          <h1>{workspace?.name ?? "Your workspaces"}</h1>
          {workspace && <span className="badge">{workspace.role}</span>}
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        {status && <p className="feedback" role="status">{status}</p>}
        {!workspace && <p>Create a workspace to start managing team access.</p>}
        {workspace && <WorkspaceNavigation className="inline desktop-sections" section={section} select={selectSection} />}
        {workspace && section === "overview" && <Overview key={workspace.id} workspace={workspace} openRun={(id) => { setLeadRun({ workspaceId: workspace.id, id }); setSection("workflows"); }} navigate={(next) => setSection(next)} />}
        {workspace && section === "assistant" && <Assistant key={workspace.id} workspace={workspace} csrf={session.csrf_token} navigate={(next) => setSection(next)} />}
        {workspace && section === "providers" && <Providers key={workspace.id} workspace={workspace} csrf={session.csrf_token} />}
        {workspace && section === "support" && <Support key={workspace.id} workspace={workspace} csrf={session.csrf_token} actor={session.id} />}
        {workspace && section === "workflows" && <Workflows key={workspace.id} workspace={workspace} csrf={session.csrf_token} actor={session.id} initialRun={leadRun?.workspaceId === workspace.id ? leadRun.id : ""} />}
        {workspace && section === "leads" && <Leads key={workspace.id} workspace={workspace} csrf={session.csrf_token} members={currentMembers?.rows ?? []} openRun={(id) => { setLeadRun({ workspaceId: workspace.id, id }); setSection("workflows"); }} />}
        {workspace && section === "team" && <section className="panel" aria-labelledby="team-heading">
          <h2 id="team-heading">Team</h2>
          {!currentMembers && <p role="status">Loading team…</p>}
          {currentMembers?.error && <p role="alert" className="error">{currentMembers.error}</p>}
          {currentMembers && !currentMembers.error && <ul className="member-list">
            {currentMembers.rows.map((member) => <li className="member" key={member.id}>
              <div className="member-identity">
                <span className="avatar" aria-hidden="true">{member.email[0].toUpperCase()}</span>
                <span>{member.email}{member.id === session.id && <small> · You</small>}</span>
              </div>
              {admin ? <div className="member-actions">
                <MemberRoleForm key={member.role} member={member} busy={busy}
                  save={(role) => void changeMember(member, role)} />
                <button type="button" disabled={busy} className="quiet" aria-label={`Remove ${member.email}`} onClick={() => void changeMember(member)}>Remove</button>
              </div> : <span className="badge">{member.role}</span>}
            </li>)}
          </ul>}
          {currentMembers?.more && <button type="button" disabled={busy} onClick={loadMore}>Load more</button>}
        </section>}
        {admin && section === "team" && <section className="panel" aria-labelledby="invite-heading">
          <h2 id="invite-heading">Invite a teammate</h2>
          <form className="invite-form" onSubmit={issueInvitation}>
            <label>Work email<input name="email" type="email" required maxLength={254} /></label>
            <label>Role<RoleSelect /></label>
            <button className="primary" disabled={busy}>Create invite link</button>
          </form>
          {invitation && <div className="invite-result">
            <label>Share this single-use link<input value={inviteLink} readOnly onFocus={(event) => event.currentTarget.select()} /></label>
            <button type="button" onClick={() => run(async () => {
              await navigator.clipboard.writeText(inviteLink);
              setStatus("Invite link copied.");
            })}>Copy link</button>
            <small>Expires {new Date(invitation.expires_at).toLocaleString()}</small>
          </div>}
        </section>}
        {admin && workspace && section === "team" && <section className="panel" aria-labelledby="delete-ws-heading">
          <h2 id="delete-ws-heading">Remove workspace</h2>
          <p>Deleting <strong>{workspace.name}</strong> permanently removes its leads, workflows, support cases, and members.</p>
          <form className="invite-form" onSubmit={(event) => {
            event.preventDefault();
            if (deleteConfirm.trim() !== workspace.name) return;
            void run(async () => {
              await api(`/workspaces/${workspace.id}`, { method: "DELETE", csrf: session.csrf_token });
              const remaining = session.workspaces.filter((item) => item.id !== workspace.id);
              setSession({ ...session, workspaces: remaining });
              setSelection(remaining[0]?.id ?? "");
              setDeleteConfirm("");
              setStatus(`Deleted workspace "${workspace.name}".`);
            });
          }}>
            <label>Type <strong>{workspace.name}</strong> to confirm
              <input ref={deleteInputRef} value={deleteConfirm} onChange={(event) => setDeleteConfirm(event.target.value)} required />
            </label>
            <button className="quiet" disabled={busy || deleteConfirm.trim() !== workspace.name}>
              Delete workspace
            </button>
          </form>
        </section>}
      </div>
    </main>
  </div>;
}
