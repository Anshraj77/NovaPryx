"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Member, type Workspace } from "./api-client";

type Lead = {
  id: string; run_id: string; name: string; company: string; email: string; consent: boolean;
  owner_id: string;
  score: number | null; score_band: typeof bands[number];
  evidence: Record<string, boolean | string | number>; follow_up_at: string | null;
};
type Funnel = { received: number; scored: number; approved: number; accepted: number };
type LeadSettings = { owner_id: string | null; email_enabled: boolean; slack_enabled: boolean; delivery_authorized: boolean };
const bands = ["Awaiting score", "Cold", "Warm", "Hot"] as const;

function LeadControls({ workspace, csrf }: { workspace: Workspace; csrf: string }) {
  const root = `/workspaces/${workspace.id}`;
  const [settings, setSettings] = useState<LeadSettings | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      api<LeadSettings>(`${root}/lead-settings`, { signal: controller.signal }),
      api<Member[]>(`${root}/members`, { signal: controller.signal }),
    ]).then(([settings, members]) => { setSettings(settings); setMembers(members); })
      .catch((failure) => { if (!controller.signal.aborted) setError(String(failure.message ?? failure)); });
    return () => controller.abort();
  }, [root]);

  async function save(event: FormEvent<HTMLFormElement>, kind: "assignment" | "integrations") {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    setError("");
    try {
      await api(`${root}/lead-settings/${kind}`, {
        method: "PUT", csrf,
        body: kind === "assignment"
          ? { owner_id: fields.get("owner_id") || null }
          : { slack_enabled: fields.has("slack_enabled"), email_enabled: fields.has("email_enabled") },
      });
      setSettings(await api<LeadSettings>(`${root}/lead-settings`));
      setMessage("Lead settings saved.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save lead settings.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="panel">
    <h2>Lead settings</h2>
    {error && <p role="alert" className="error">{error}</p>}
    {message && <p role="status">{message}</p>}
    {!settings && !error && <p role="status">Loading lead settings…</p>}
    {settings && <>
      <form className="stack" onSubmit={(event) => void save(event, "assignment")}>
        <label>Default lead owner<select name="owner_id" key={settings.owner_id} defaultValue={settings.owner_id ?? ""}>
          <option value="">Person who submitted the lead</option>
          {members.filter((member) => member.role !== "Viewer").map((member) =>
            <option key={member.id} value={member.id}>{member.email}</option>)}
        </select></label>
        <button disabled={busy}>Save assignment</button>
      </form>
      {workspace.role === "Admin" && <form className="stack" onSubmit={(event) => void save(event, "integrations")}>
        <h3>Delivery controls</h3>
        <p>{settings.delivery_authorized ? "Workspace authorized by this deployment." : "Delivery requires deployment authorization."}</p>
        <label><input type="checkbox" name="slack_enabled" defaultChecked={settings.slack_enabled} /> Enable Slack alerts</label>
        <label><input type="checkbox" name="email_enabled" defaultChecked={settings.email_enabled} /> Enable approved email</label>
        <button disabled={busy}>Save delivery controls</button>
      </form>}
    </>}
  </section>;
}

export function Leads({ workspace, csrf, openRun }: {
  workspace: Workspace; csrf: string; openRun: (id: string) => void;
}) {
  const path = `/workspaces/${workspace.id}/leads`;
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [funnel, setFunnel] = useState<Funnel | null>(null);
  const [view, setView] = useState<"list" | "board">("list");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const writable = workspace.role !== "Viewer";

  useEffect(() => {
    const controller = new AbortController();
    const load = () => Promise.all([
      api<Lead[]>(path, { signal: controller.signal }),
      api<Funnel>(`/workspaces/${workspace.id}/lead-funnel`, { signal: controller.signal }),
    ]).then(([leads, funnel]) => { setLeads(leads); setFunnel(funnel); }).catch((failure) => {
      if (!controller.signal.aborted) setError(String(failure.message ?? failure));
    });
    void load();
    const timer = window.setInterval(load, 4000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [path, workspace.id]);

  async function write(endpoint: string, body?: object) {
    setBusy(true);
    setError("");
    try {
      await api(endpoint, { method: "POST", csrf, body });
      setLeads(await api<Lead[]>(path));
      return true;
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The request failed.");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    if (await write(path, {
      name: fields.get("name"), company: fields.get("company"), email: fields.get("email"),
      notes: fields.get("notes"), consent: fields.has("consent"), budget: fields.has("budget"),
      timing: fields.has("timing"), fit: fields.has("fit"),
      specificity: fields.has("specificity"),
    })) form.reset();
  }

  function leadCard(lead: Lead) {
    return <li key={lead.id} className="member">
      <div><strong>{lead.name} · {lead.company}</strong><p>{lead.email}</p>
        <p>{lead.score === null ? lead.score_band : `${lead.score}/100 · ${lead.score_band}`} · {lead.consent ? "Email consent recorded" : "Email suppressed"}</p>
        {lead.score !== null && <p>Budget {lead.evidence.budget ? 25 : 0} · Timing {lead.evidence.timing ? 20 : 0} · Fit {lead.evidence.fit ? 40 : 0} · Requirements {lead.evidence.specificity ? 15 : 0}</p>}
        {lead.follow_up_at && <p>Next follow-up {new Date(lead.follow_up_at).toLocaleDateString()}</p>}
      </div>
      <button type="button" onClick={() => openRun(lead.run_id)}>Open execution</button>
      {writable && lead.consent && <button type="button" disabled={busy}
        onClick={() => void write(`${path}/${lead.id}/opt-out`)}>Record opt-out</button>}
    </li>;
  }

  return <>
    {error && <p role="alert" className="error">{error}</p>}
    {funnel && <section className="panel">
      <h2>Lead funnel</h2>
      <dl className="lead-funnel">
        <div><dt>Received</dt><dd>{funnel.received}</dd></div>
        <div><dt>Scored</dt><dd>{funnel.scored}</dd></div>
        <div><dt>Approved</dt><dd>{funnel.approved}</dd></div>
        <div><dt>Accepted by SMTP</dt><dd>{funnel.accepted}</dd></div>
      </dl>
    </section>}
    {writable && <section className="panel">
      <h2>Add a lead</h2>
      <form className="stack" onSubmit={submit}>
        <label>Name<input name="name" required maxLength={120} /></label>
        <label>Company<input name="company" required maxLength={120} /></label>
        <label>Email<input name="email" type="email" required maxLength={254} /></label>
        <label>Qualification notes<textarea name="notes" maxLength={2000} /></label>
        <fieldset>
          <legend>Confirmed evidence</legend>
          {Object.entries({ budget: "Confirmed budget", timing: "Confirmed timing", fit: "Confirmed fit",
            specificity: "Specific requirements",
            consent: "Lead opted in to email follow-up" }).map(([key, label]) =>
            <label key={key}><input type="checkbox" name={key} /> {label}</label>)}
        </fieldset>
        <button className="primary" disabled={busy}>Queue lead</button>
      </form>
      <details><summary>Import CSV</summary>
        <form className="stack" onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget;
          if (await write(`${path}/import`, { data: new FormData(form).get("csv") })) form.reset();
        }}>
          <label>CSV with name, company and email headers
            <textarea name="csv" required maxLength={50000} /></label>
          <button disabled={busy}>Import leads</button>
        </form>
      </details>
    </section>}
    <section className="panel">
      <h2>Lead records</h2>
      <div className="inline">
        <button type="button" aria-pressed={view === "list"} onClick={() => setView("list")}>List</button>
        <button type="button" aria-pressed={view === "board"} onClick={() => setView("board")}>Score board</button>
      </div>
      {!leads && !error && <p role="status">Loading leads…</p>}
      {leads?.length === 0 && <p>No leads yet.</p>}
      {view === "list" ? <ul className="member-list">{leads?.map(leadCard)}</ul> : <div className="lead-board">
        {bands.map((group) => {
          const cards = leads?.filter((lead) => lead.score_band === group) ?? [];
          return <section key={group} className="lead-column">
            <h3>{group} <span className="badge">{cards.length}</span></h3>
            <ul className="member-list">{cards.map(leadCard)}</ul>
          </section>;
        })}
      </div>}
    </section>
    {(workspace.role === "Admin" || workspace.role === "Manager") && <LeadControls workspace={workspace} csrf={csrf} />}
  </>;
}
