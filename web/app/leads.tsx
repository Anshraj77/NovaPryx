"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Member, type Workspace } from "./api-client";

type Lead = {
  id: string; run_id: string; name: string; company: string; email: string; consent: boolean;
  owner_id: string; status: string;
  score: number | null; score_band: typeof bands[number];
  evidence: Record<string, boolean | string | number>; follow_up_at: string | null;
};
type Funnel = { received: number; scored: number; approved: number; accepted: number };
type LeadSettings = { owner_id: string | null; email_enabled: boolean; slack_enabled: boolean; delivery_authorized: boolean };
const bands = ["Awaiting score", "Cold", "Warm", "Hot"] as const;
const workflowStatuses = ["queued", "waiting_approval", "completed", "rejected", "needs_review", "delivery_issue", "failed"];
type LeadPage = { records: Lead[]; total: number; page_size: number };
type LeadDetail = {
  lead: Lead;
  score_breakdown: {
    fit: number; budget: number; timing: number; specificity: number;
    total: number | null; band: string; rule: number; quotes: string[]; notes: string;
  };
  events: { id: string; event: string; note: string | null; created_at: string }[];
};

function statusLabel(status: string) {
  return status.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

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

export function Leads({ workspace, csrf, members, openRun }: {
  workspace: Workspace; csrf: string; members: Member[]; openRun: (id: string) => void;
}) {
  const root = `/workspaces/${workspace.id}`;
  const path = `${root}/leads`;
  const [filters, setFilters] = useState("");
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [results, setResults] = useState<{ query: string; data: LeadPage } | null>(null);
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [funnel, setFunnel] = useState<Funnel | null>(null);
  const [view, setView] = useState<"list" | "board">("list");
  const [selectedLead, setSelectedLead] = useState<LeadDetail | null>(null);
  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [bulkOwner, setBulkOwner] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const writable = workspace.role !== "Viewer";
  const canBulk = workspace.role === "Admin" || workspace.role === "Manager";
  const query = `${root}/lead-records?page=${page}${filters ? `&${filters}` : ""}`;
  const data = results?.query === query ? results.data : null;
  const leads = data?.records ?? [];

  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    const load = async () => {
      if (pending) return;
      pending = true;
      try {
        const [data, counts] = await Promise.all([
          api<LeadPage>(query, { signal: controller.signal }),
          api<Funnel>(`${root}/lead-funnel`, { signal: controller.signal }),
        ]);
        if (controller.signal.aborted) return;
        setResults({ query, data });
        setFunnel(counts);
        setLoadError("");
        const lastPage = Math.max(1, Math.ceil(data.total / data.page_size));
        if (page > lastPage) setPage(lastPage);
      } catch (failure) {
        if (!controller.signal.aborted) setLoadError(failure instanceof Error ? failure.message : "Could not load lead records.");
      } finally { pending = false; }
    };
    const initial = window.setTimeout(load, 200);
    const timer = window.setInterval(load, 4000);
    return () => { controller.abort(); window.clearTimeout(initial); window.clearInterval(timer); };
  }, [query, root, page, refresh]);

  function updateFilters(form: HTMLFormElement) {
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) if (typeof value === "string" && value.trim()) params.set(key, value.trim());
    setFilters(params.toString());
    setPage(1);
    setLoadError("");
  }

  async function exportCsv() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`/api/v1${root}/lead-records/export?${filters}`, { cache: "no-store" });
      if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail ?? "Could not export leads.");
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "novapryx-leads.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice("CSV download started.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not export leads.");
    } finally { setBusy(false); }
  }

  async function write(endpoint: string, body?: object) {
    setBusy(true);
    setError("");
    try {
      await api(endpoint, { method: "POST", csrf, body });
      setRefresh((current) => current + 1);
      setNotice(endpoint.endsWith("opt-out") ? "Email opt-out recorded." : "Lead intake queued.");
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

  async function inspectLead(leadId: string) {
    setError("");
    try {
      const detail = await api<LeadDetail>(`${path}/${leadId}`);
      setSelectedLead(detail);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not load lead details.");
    }
  }

  async function patchLead(leadId: string, body: { owner_id?: string; consent?: boolean }) {
    setBusy(true);
    setError("");
    try {
      await api(`${path}/${leadId}`, { method: "PATCH", csrf, body });
      setRefresh((current) => current + 1);
      await inspectLead(leadId);
      setNotice("Lead updated.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not update lead.");
    } finally {
      setBusy(false);
    }
  }

  async function bulkAssign() {
    if (!checkedIds.length || !bulkOwner) return;
    setBusy(true);
    setError("");
    try {
      const res = await api<{ updated: number }>(`${path}/bulk-assign`, {
        method: "POST",
        csrf,
        body: { lead_ids: checkedIds, owner_id: bulkOwner },
      });
      setCheckedIds([]);
      setRefresh((current) => current + 1);
      setNotice(`Updated owner for ${res.updated} lead(s).`);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Bulk assignment failed.");
    } finally {
      setBusy(false);
    }
  }

  function leadCard(lead: Lead) {
    const checked = checkedIds.includes(lead.id);
    return <li key={lead.id} className="member">
      <div>
        {canBulk && <label className="inline"><input type="checkbox" checked={checked} onChange={(event) => {
          setCheckedIds((prev) => event.target.checked ? [...prev, lead.id] : prev.filter((id) => id !== lead.id));
        }} /> Select</label>}
        <strong>{lead.name} · {lead.company}</strong><p>{lead.email}</p>
        <p>{statusLabel(lead.status)} · Owner: {members.find((member) => member.id === lead.owner_id)?.email ?? lead.owner_id}</p>
        <p>{lead.score === null ? lead.score_band : `${lead.score}/100 · ${lead.score_band}`} · {lead.consent ? "Email consent recorded" : "Email suppressed"}</p>
        {lead.score !== null && <p>Budget {lead.evidence.budget ? 25 : 0} · Timing {lead.evidence.timing ? 20 : 0} · Fit {lead.evidence.fit ? 40 : 0} · Requirements {lead.evidence.specificity ? 15 : 0}</p>}
        {lead.follow_up_at && <p>Next follow-up {new Date(lead.follow_up_at).toLocaleDateString()}</p>}
      </div>
      <div className="inline">
        <button type="button" onClick={() => void inspectLead(lead.id)}>Details</button>
        <button type="button" onClick={() => openRun(lead.run_id)}>Open execution</button>
        {writable && lead.consent && <button type="button" disabled={busy}
          onClick={() => void write(`${path}/${lead.id}/opt-out`)}>Record opt-out</button>}
      </div>
    </li>;
  }

  return <>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status" className="feedback">{notice}</p>}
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
      <form className="provider-fields" onChange={(event) => updateFilters(event.currentTarget)} onSubmit={(event) => event.preventDefault()} onReset={() => { setFilters(""); setPage(1); setLoadError(""); }}>
        <label>Search leads<input type="search" name="q" maxLength={254} placeholder="Name, email, or company" /></label>
        <label>Qualification score<select name="band"><option value="">All scores</option>
          {["unscored", "cold", "warm", "hot"].map((band, index) => <option value={band} key={band}>{bands[index]}</option>)}
        </select></label>
        <label>Workflow status<select name="status"><option value="">All statuses</option>
          {workflowStatuses.map((item) => <option value={item} key={item}>{statusLabel(item)}</option>)}
        </select></label>
        <label>Owner<select name="owner"><option value="">All owners</option>
          {members.map((member) => <option key={member.id} value={member.id}>{member.email}</option>)}
        </select></label>
        <label>Email consent<select name="consent"><option value="">Any consent</option><option value="true">Opted in</option><option value="false">Suppressed</option></select></label>
        <label>Created from (UTC)<input type="date" name="since" /></label>
        <label>Created through (UTC)<input type="date" name="until" /></label>
        <label>Sort by<select name="sort"><option value="">Newest first</option><option value="oldest">Oldest first</option><option value="score">Highest score</option><option value="name">Name A–Z</option></select></label>
        <button type="reset">Reset filters</button>
        <button type="button" disabled={busy || !data?.total} onClick={() => void exportCsv()}>Export matching CSV</button>
      </form>
      <div className="inline">
        <button type="button" aria-pressed={view === "list"} onClick={() => setView("list")}>List</button>
        <button type="button" aria-pressed={view === "board"} onClick={() => setView("board")}>Score board</button>
      </div>
      {canBulk && checkedIds.length > 0 && <div className="inline" role="region" aria-label="Bulk lead actions">
        <span>{checkedIds.length} selected</span>
        <select aria-label="Bulk assign owner" value={bulkOwner} onChange={(event) => setBulkOwner(event.target.value)}>
          <option value="">Choose owner…</option>
          {members.filter((m) => m.role !== "Viewer").map((m) => <option key={m.id} value={m.id}>{m.email}</option>)}
        </select>
        <button type="button" disabled={busy || !bulkOwner} onClick={() => void bulkAssign()}>Assign selected</button>
        <button type="button" onClick={() => setCheckedIds([])}>Clear</button>
      </div>}
      {loadError && <p className="error" role="alert">{loadError}</p>}
      {!data && !loadError && <div role="status" className="loading-records">Loading leads…<span /><span /></div>}
      {data?.total === 0 && <p>{filters ? "No leads match these filters." : "No leads yet. Leads appear here after intake."}</p>}
      {leads.length > 0 && (view === "list" ? <ul className="member-list">{leads.map(leadCard)}</ul> : <div className="lead-board">
        {bands.map((group) => {
          const cards = leads?.filter((lead) => lead.score_band === group) ?? [];
          return <section key={group} className="lead-column">
            <h3>{group} <span className="badge">{cards.length}</span></h3>
            <ul className="member-list">{cards.map(leadCard)}</ul>
          </section>;
        })}
      </div>)}
      {data && data.total > 0 && <nav className="inline" aria-label="Lead record pages">
        <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
        <p role="status">Page {page} of {Math.ceil(data.total / data.page_size)} · {data.total} matching leads</p>
        <button type="button" disabled={page * data.page_size >= data.total} onClick={() => setPage(page + 1)}>Next</button>
      </nav>}
    </section>
    {selectedLead && <section className="panel" aria-labelledby="lead-detail-heading">
      <div className="overview-header">
        <h2 id="lead-detail-heading">{selectedLead.lead.name} · {selectedLead.lead.company}</h2>
        <button type="button" onClick={() => setSelectedLead(null)}>Close</button>
      </div>
      <p>{selectedLead.lead.email} · {selectedLead.score_breakdown.total ?? "Pending"}/100 ({selectedLead.score_breakdown.band}) · Rule v{selectedLead.score_breakdown.rule}</p>
      <dl className="lead-funnel">
        <div><dt>Fit</dt><dd>{selectedLead.score_breakdown.fit}/40</dd></div>
        <div><dt>Budget</dt><dd>{selectedLead.score_breakdown.budget}/25</dd></div>
        <div><dt>Timing</dt><dd>{selectedLead.score_breakdown.timing}/20</dd></div>
        <div><dt>Requirements</dt><dd>{selectedLead.score_breakdown.specificity}/15</dd></div>
      </dl>
      {selectedLead.score_breakdown.notes && <p><strong>Notes:</strong> {selectedLead.score_breakdown.notes}</p>}
      {selectedLead.score_breakdown.quotes.length > 0 && <p><strong>Extracted quotes:</strong> {selectedLead.score_breakdown.quotes.join(" · ")}</p>}
      {writable && <div className="inline">
        <label>Owner<select value={selectedLead.lead.owner_id} disabled={busy}
          onChange={(event) => void patchLead(selectedLead.lead.id, { owner_id: event.target.value })}>
          {members.filter((m) => m.role !== "Viewer").map((m) => <option key={m.id} value={m.id}>{m.email}</option>)}
        </select></label>
        <button type="button" disabled={busy}
          onClick={() => void patchLead(selectedLead.lead.id, { consent: !selectedLead.lead.consent })}>
          {selectedLead.lead.consent ? "Withdraw consent" : "Record consent"}
        </button>
        <button type="button" onClick={() => openRun(selectedLead.lead.run_id)}>Open execution</button>
      </div>}
      <h3>Activity timeline</h3>
      <ol className="member-list">
        {selectedLead.events.map((ev) => <li key={ev.id} className="member">
          <div><strong>{statusLabel(ev.event)}</strong>{ev.note && <p>{ev.note}</p>}</div>
          <time dateTime={ev.created_at}>{new Date(ev.created_at).toLocaleString()}</time>
        </li>)}
      </ol>
    </section>}
    {(workspace.role === "Admin" || workspace.role === "Manager") && <LeadControls workspace={workspace} csrf={csrf} />}
  </>;
}
