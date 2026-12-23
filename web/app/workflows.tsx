"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Workspace } from "./api-client";

type Run = { id: string; status: string; created_by: string; created_at: string; version: number };
type Approval = { id: string; status: string; digest: string; snapshot: { note: string } };
type Audit = { id: string; event: string; note: string | null; created_at: string };
type Detail = { run: Run; approval: Approval | null; events: Audit[] };

const labels: Record<string, string> = {
  queued: "Queued", waiting_approval: "Waiting for approval", rejected: "Rejected",
  completed: "Published", failed: "Failed", pending: "Pending",
  run_queued: "Run queued", approval_requested: "Approval requested",
  approval_approved: "Note approved", approval_rejected: "Note rejected",
  workspace_note_published: "Workspace note published", retry_limit_reached: "Retry limit reached",
};

const reason = (error: unknown) => error instanceof Error ? error.message : "The request failed.";

export function Workflows({ workspace, csrf, actor }: {
  workspace: Workspace; csrf: string; actor: string;
}) {
  const root = `/workspaces/${workspace.id}`;
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [chosen, setChosen] = useState("");
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = chosen || runs?.[0]?.id;
  const current = detail?.run.id === selected ? detail : null;
  const approval = current?.approval;
  const canReview = workspace.role === "Admin" || workspace.role === "Manager";

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const refresh = () => {
      api<Run[]>(`${root}/workflow-runs`, { signal }).then(setRuns).catch((failure) => {
        if (!signal.aborted) setError(reason(failure));
      });
      if (selected) api<Detail>(`${root}/workflow-runs/${selected}`, { signal }).then(setDetail).catch((failure) => {
        if (!signal.aborted) setError(reason(failure));
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 3000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [root, selected]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError("");
    try {
      const run = await api<Run>(`${root}/workflow-runs`, {
        method: "POST", csrf, body: { note: data.get("note") },
      });
      setRuns((entries) => [run, ...(entries ?? [])].slice(0, 50));
      setChosen(run.id);
      form.reset();
    } catch (failure) {
      setError(reason(failure));
    } finally {
      setBusy(false);
    }
  }

  async function decide(decision: "approved" | "rejected") {
    if (!approval || !selected) return;
    setBusy(true);
    setError("");
    try {
      await api(`${root}/workflow-approvals/${approval.id}/decision`, {
        method: "POST", csrf, body: { decision, digest: approval.digest },
      });
      setDetail(await api<Detail>(`${root}/workflow-runs/${selected}`));
    } catch (failure) {
      setError(reason(failure));
    } finally {
      setBusy(false);
    }
  }

  return <>
    {error && <p className="error" role="alert">{error}</p>}
    {workspace.role !== "Viewer" && <section className="panel">
      <h2>Submit a workspace note</h2>
      <form className="stack" onSubmit={submit}>
        <label>Note<textarea name="note" required maxLength={1000} /></label>
        <div><button className="primary" disabled={busy}>Submit for approval</button></div>
      </form>
    </section>}
    <section className="panel">
      <h2>Workflow executions</h2>
      {!runs && !error && <p role="status">Loading executions…</p>}
      {runs?.length === 0 && <p>No workflow runs yet.</p>}
      {Boolean(runs?.length) && <ol className="member-list">{runs?.map((run) => <li key={run.id} className="member">
        <button type="button" aria-current={selected === run.id ? "true" : undefined}
          onClick={() => setChosen(run.id)}>Workspace note · {new Date(run.created_at).toLocaleString()}</button>
        <span className="badge">{labels[run.status] ?? run.status}</span>
      </li>)}</ol>}
    </section>
    {current && <section className="panel">
      <h2>Execution detail</h2>
      <p>Workflow version {current.run.version} · {labels[current.run.status] ?? current.run.status}</p>
      {approval?.status === "pending" && <div className="stack">
        <h2>Approval request</h2>
        <pre className="provider-result">{approval.snapshot.note}</pre>
        {canReview && current.run.created_by !== actor
          ? <div className="inline">
            <button type="button" className="primary" disabled={busy} onClick={() => void decide("approved")}>Approve note</button>
            <button type="button" className="quiet" disabled={busy} onClick={() => void decide("rejected")}>Reject note</button>
          </div>
          : <p>Waiting for a workspace Manager or Admin who did not submit the note.</p>}
      </div>}
      <ol className="member-list">{current.events.map((entry) => <li key={entry.id} className="member">
        <div><strong>{labels[entry.event] ?? entry.event}</strong>
          {entry.note && <p className="published-note">{entry.note}</p>}
        </div>
        <time dateTime={entry.created_at}>{new Date(entry.created_at).toLocaleString()}</time>
      </li>)}</ol>
    </section>}
  </>;
}
