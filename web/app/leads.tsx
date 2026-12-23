"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Workspace } from "./api-client";

type Lead = {
  id: string; run_id: string; name: string; company: string; email: string; consent: boolean;
  score: number | null; evidence: Record<string, boolean | string | number>; follow_up_at: string | null;
};

export function Leads({ workspace, csrf, openRun }: {
  workspace: Workspace; csrf: string; openRun: (id: string) => void;
}) {
  const path = `/workspaces/${workspace.id}/leads`;
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const writable = workspace.role !== "Viewer";

  useEffect(() => {
    const controller = new AbortController();
    const load = () => api<Lead[]>(path, { signal: controller.signal }).then(setLeads).catch((failure) => {
      if (!controller.signal.aborted) setError(String(failure.message ?? failure));
    });
    void load();
    const timer = window.setInterval(load, 4000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [path]);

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

  return <>
    {error && <p role="alert" className="error">{error}</p>}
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
      {!leads && !error && <p role="status">Loading leads…</p>}
      {leads?.length === 0 && <p>No leads yet.</p>}
      <ul className="member-list">{leads?.map((lead) => <li key={lead.id} className="member">
        <div><strong>{lead.name} · {lead.company}</strong><p>{lead.email}</p>
          <p>{lead.score === null ? "Awaiting score" : `${lead.score}/100 · ${lead.score >= 75 ? "Hot" : lead.score >= 50 ? "Warm" : "Cold"}`} · {lead.consent ? "Email consent recorded" : "Email suppressed"}</p>
          {lead.score !== null && <p>Budget {lead.evidence.budget ? 25 : 0} · Timing {lead.evidence.timing ? 20 : 0} · Fit {lead.evidence.fit ? 40 : 0} · Requirements {lead.evidence.specificity ? 15 : 0}</p>}
          {lead.follow_up_at && <p>Next follow-up {new Date(lead.follow_up_at).toLocaleDateString()}</p>}
        </div>
        <button type="button" onClick={() => openRun(lead.run_id)}>Open execution</button>
        {writable && lead.consent && <button type="button" disabled={busy}
          onClick={() => void write(`${path}/${lead.id}/opt-out`)}>Record opt-out</button>}
      </li>)}</ul>
    </section>
  </>;
}
