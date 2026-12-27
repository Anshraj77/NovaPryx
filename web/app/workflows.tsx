"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Workspace } from "./api-client";

type Run = { id: string; status: string; created_by: string; created_at: string; version: number; workflow: string };
type Approval = { id: string; status: string; digest: string; snapshot: Record<string, string>; revision: number; edited_by: string | null };
type Audit = { id: string; event: string; note: string | null; created_at: string };
type Detail = { run: Run; approval: Approval | null; events: Audit[] };
type Monitor = { totals: Record<string, number>; events: (Audit & { run_id: string })[] };
type WorkflowDef = { name: string; version: number; definition: { nodes?: Record<string, string> }; run_count: number };

const labels: Record<string, string> = {
  delivery_issue: "Delivery issue", needs_review: "Needs review",
  lead_received: "Lead received", lead_qualified: "Lead scored",
  lead_draft_revised: "Follow-up draft revised",
  email_applied: "Accepted by SMTP", email_blocked: "Email blocked",
  email_failed: "Email rejected", email_needs_review: "Email needs review",
  slack_applied: "Slack accepted", slack_blocked: "Slack blocked",
  slack_failed: "Slack rejected", slack_needs_review: "Slack needs review",
  queued: "Queued", waiting_approval: "Waiting for approval", rejected: "Rejected",
  completed: "Published", failed: "Failed", pending: "Pending",
  run_queued: "Run queued", approval_requested: "Approval requested",
  approval_approved: "Note approved", approval_rejected: "Note rejected",
  workspace_note_published: "Workspace note published", retry_limit_reached: "Retry limit reached",
};

const reason = (error: unknown) => error instanceof Error ? error.message : "The request failed.";

export function Workflows({ workspace, csrf, actor, initialRun }: {
  workspace: Workspace; csrf: string; actor: string; initialRun: string;
}) {
  const root = `/workspaces/${workspace.id}`;
  const [runs, setRuns] = useState<Run[] | null>(null);
  const [chosen, setChosen] = useState(initialRun);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [monitor, setMonitor] = useState<Monitor | null>(null);
  const [monitorError, setMonitorError] = useState("");
  const [definitions, setDefinitions] = useState<WorkflowDef[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const selected = chosen || runs?.[0]?.id;
  const current = detail?.run.id === selected ? detail : null;
  const approval = current?.approval;
  const canReview = workspace.role === "Admin" || workspace.role === "Manager";
  const writable = workspace.role !== "Viewer";

  useEffect(() => {
    const controller = new AbortController();
    const refresh = () => {
      api<Monitor>(`${root}/workflow-monitor`, { signal: controller.signal })
        .then((data) => { setMonitor(data); setMonitorError(""); })
        .catch((failure) => { if (!controller.signal.aborted) setMonitorError(reason(failure)); });
      api<WorkflowDef[]>(`${root}/workflows`, { signal: controller.signal })
        .then(setDefinitions)
        .catch(() => {});
    };
    void refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [root]);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const runsUrl = statusFilter ? `${root}/workflow-runs?status=${encodeURIComponent(statusFilter)}` : `${root}/workflow-runs`;
    const refresh = () => {
      api<Run[]>(runsUrl, { signal }).then(setRuns).catch((failure) => {
        if (!signal.aborted) setError(reason(failure));
      });
      if (selected) api<Detail>(`${root}/workflow-runs/${selected}`, { signal }).then(setDetail).catch((failure) => {
        if (!signal.aborted) setError(reason(failure));
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 3000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [root, selected, statusFilter]);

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

  async function revise(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!approval || !selected) return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api(`${root}/lead-drafts/${selected}/revisions`, {
        method: "POST", csrf,
        body: { approval_id: approval.id, subject: fields.get("subject"), body: fields.get("body") },
      });
      setDetail(await api<Detail>(`${root}/workflow-runs/${selected}`));
    } catch (failure) {
      setError(reason(failure));
    } finally {
      setBusy(false);
    }
  }

  async function reconcile(event: FormEvent<HTMLFormElement>, kind: "email" | "slack") {
    event.preventDefault();
    if (!selected) return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api(`${root}/lead-deliveries/${selected}/${kind}/reconcile`, {
        method: "POST", csrf, body: { outcome: fields.get("outcome"), evidence: fields.get("evidence") },
      });
      setDetail(await api<Detail>(`${root}/workflow-runs/${selected}`));
    } catch (failure) {
      setError(reason(failure));
    } finally {
      setBusy(false);
    }
  }

  async function runAction(action: "retry" | "cancel") {
    if (!selected) return;
    setBusy(true);
    setError("");
    try {
      await api(`${root}/workflow-runs/${selected}/${action}`, { method: "POST", csrf });
      setDetail(await api<Detail>(`${root}/workflow-runs/${selected}`));
    } catch (failure) {
      setError(reason(failure));
    } finally {
      setBusy(false);
    }
  }

  return <>
    {definitions.length > 0 && <section className="panel">
      <h2>Workflow definitions</h2>
      <ul className="member-list">
        {definitions.map((def) => <li key={`${def.name}-${def.version}`} className="member">
          <div>
            <strong>{def.name === "lead-qualification" ? "Lead qualification" : "Workspace note"} (v{def.version})</strong>
            <p>Nodes: {Object.keys(def.definition.nodes ?? {}).join(" → ")}</p>
          </div>
          <span className="badge">{def.run_count} runs</span>
        </li>)}
      </ul>
    </section>}
    <section className="panel">
      <h2>Execution monitoring</h2>
      {monitorError && <p role="alert" className="error">{monitorError}</p>}
      {!monitor && !monitorError && <div role="status" className="loading-records">Loading execution history…<span /><span /></div>}
      {monitor && <>
        {Object.keys(monitor.totals).length ? <dl className="lead-funnel">{Object.entries(monitor.totals).sort().map(([status, total]) =>
          <div key={status}><dt>{status === "completed" ? "Completed" : labels[status] ?? status}</dt><dd>{total}</dd></div>)}</dl> : <p>No workflow executions yet.</p>}
        {monitor.events.length > 0 && <details><summary>Latest audit events</summary>
          <ol>{monitor.events.map((event) => <li key={event.id} className="member">
            <div><strong>{labels[event.event] ?? event.event}</strong><p>{new Date(event.created_at).toLocaleString()}</p></div>
            <button type="button" onClick={() => setChosen(event.run_id)}>View execution</button>
          </li>)}</ol>
        </details>}
      </>}
    </section>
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
      <div className="inline" role="group" aria-label="Filter workflow status">
        {[
          { value: "", label: "All" },
          { value: "waiting_approval", label: "Waiting approval" },
          { value: "needs_review", label: "Needs review" },
          { value: "completed", label: "Completed" },
          { value: "failed", label: "Failed" },
          { value: "cancelled", label: "Cancelled" },
        ].map((item) => <button key={item.value || "all"} type="button"
          aria-pressed={statusFilter === item.value}
          onClick={() => setStatusFilter(item.value)}>{item.label}</button>)}
      </div>
      {!runs && !error && <p role="status">Loading executions…</p>}
      {runs?.length === 0 && <p>No workflow runs yet.</p>}
      {Boolean(runs?.length) && <ol className="member-list">{runs?.map((run) => <li key={run.id} className="member">
        <button type="button" aria-current={selected === run.id ? "true" : undefined}
          onClick={() => setChosen(run.id)}>{run.workflow === "lead-qualification" ? "Lead qualification" : "Workspace note"} · {new Date(run.created_at).toLocaleString()}</button>
        <span className="badge">{labels[run.status] ?? run.status}</span>
      </li>)}</ol>}
    </section>
    {current && <section className="panel">
      <div className="overview-header">
        <h2>Execution detail</h2>
        {writable && <div className="inline">
          {(current.run.status === "failed" || current.run.status === "delivery_issue") &&
            <button type="button" disabled={busy} onClick={() => void runAction("retry")}>Retry run</button>}
          {(current.run.status === "queued" || current.run.status === "waiting_approval") &&
            <button type="button" className="quiet" disabled={busy} onClick={() => void runAction("cancel")}>Cancel run</button>}
        </div>}
      </div>
      <p>Workflow version {current.run.version} · {labels[current.run.status] ?? current.run.status}</p>
      {approval?.status === "pending" && <div className="stack">
        <h2>Approval request</h2>
        {approval.snapshot.action === "lead_follow_up" ? <>
          <p>Draft revision {approval.revision}</p>
          <dl><dt>From</dt><dd>{approval.snapshot.sender || "Not configured"}</dd>
            <dt>To</dt><dd>{approval.snapshot.recipient}</dd>
            <dt>Subject</dt><dd>{approval.snapshot.subject}</dd></dl>
          <pre className="provider-result">{approval.snapshot.body}</pre>
          {(canReview || (workspace.role !== "Viewer" && current.run.created_by === actor)) &&
            <details key={approval.id}><summary>Edit follow-up draft</summary>
              <form className="stack" onSubmit={revise}>
                <label>Subject<input name="subject" defaultValue={approval.snapshot.subject} required maxLength={160} /></label>
                <label>Message<textarea name="body" defaultValue={approval.snapshot.body} required maxLength={4000} /></label>
                <button disabled={busy}>Save and request approval</button>
              </form>
            </details>}
        </> : <pre className="provider-result">{approval.snapshot.note}</pre>}
        {canReview && current.run.created_by !== actor && approval.edited_by !== actor
          ? <div className="inline">
            <button type="button" className="primary" disabled={busy} onClick={() => void decide("approved")}>Approve action</button>
            <button type="button" className="quiet" disabled={busy} onClick={() => void decide("rejected")}>Reject action</button>
          </div>
          : <p>Waiting for a Manager or Admin who did not submit the run or edit this draft.</p>}
      </div>}
      {canReview && (["email", "slack"] as const).filter((kind) =>
        current.events.some((entry) => entry.event === `${kind}_needs_review`) &&
        !current.events.some((entry) => entry.event.startsWith(`${kind}_reconciled_`))
      ).map((kind) => <form className="stack" key={kind} onSubmit={(event) => void reconcile(event, kind)}>
        <h2>Review {kind === "email" ? "email" : "Slack"} outcome</h2>
        <label>Provider outcome<select name="outcome">
          <option value="applied">Confirmed accepted</option>
          <option value="failed">Confirmed rejected</option>
        </select></label>
        <label>Provider evidence<input name="evidence" required maxLength={400} /></label>
        <button disabled={busy}>Record outcome</button>
      </form>)}
      <ol className="member-list">{current.events.map((entry) => <li key={entry.id} className="member">
        <div><strong>{labels[entry.event] ?? entry.event}</strong>
          {entry.note && <p className="published-note">{entry.note}</p>}
        </div>
        <time dateTime={entry.created_at}>{new Date(entry.created_at).toLocaleString()}</time>
      </li>)}</ol>
    </section>}
  </>;
}
