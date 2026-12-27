"use client";

import { useEffect, useState } from "react";
import { api, type Workspace } from "./api-client";

type ProviderState = {
  provider: "ollama" | "openai";
  status: string;
  endpoint: string | null;
  has_credential: boolean;
};

type OverviewData = {
  leads: {
    total: number;
    hot: number;
    warm: number;
    cold: number;
    unscored: number;
    consented: number;
    avg_score: number | null;
  };
  workflows: Record<string, number>;
  pending_approvals: {
    approval_id: string;
    run_id: string;
    workflow: string;
    revision: number;
    created_at: string;
    lead_name: string | null;
    lead_company: string | null;
  }[];
  recent_activity: {
    id: string;
    run_id: string;
    event: string;
    note: string | null;
    created_at: string;
  }[];
  providers: ProviderState[];
  ai_usage: {
    total_calls: number;
    succeeded_calls: number;
    failed_calls: number;
    avg_latency_ms: number | null;
    total_input_tokens: number;
    total_output_tokens: number;
    total_cost_usd: string;
  };
  integrations: {
    delivery_authorized: boolean;
    slack_enabled: boolean;
    email_enabled: boolean;
    slack_configured: boolean;
    smtp_configured: boolean;
    webhook_configured: boolean;
  };
  support: {
    live_open: number;
    live_resolved: number;
    sample_total: number;
  };
};

function labelFor(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}

export function Overview({
  workspace,
  openRun,
  navigate,
}: {
  workspace: Workspace;
  openRun: (runId: string) => void;
  navigate: (section: "leads" | "workflows" | "providers" | "support" | "assistant") => void;
}) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const load = () =>
      api<OverviewData>(`/workspaces/${workspace.id}/overview`, { signal: controller.signal })
        .then((next) => {
          setData(next);
          setError("");
        })
        .catch((failure) => {
          if (!controller.signal.aborted) {
            setError(failure instanceof Error ? failure.message : "Could not load overview.");
          }
        });
    void load();
    const timer = window.setInterval(load, 10000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [workspace.id]);

  if (error) {
    return (
      <section className="panel">
        <p role="alert" className="error">{error}</p>
      </section>
    );
  }

  if (!data) {
    return (
      <section className="panel" aria-busy="true">
        <h2>Workspace overview</h2>
        <div role="status" className="loading-records">
          Loading workspace metrics…
          <span />
          <span />
        </div>
      </section>
    );
  }

  const totalRuns = Object.values(data.workflows).reduce((sum, count) => sum + count, 0);
  const completedRuns = data.workflows.completed ?? 0;
  const totalLeads = data.leads.total || 1;
  const bands = [
    { label: "Hot (75–100)", count: data.leads.hot, cls: "bar-hot" },
    { label: "Warm (50–74)", count: data.leads.warm, cls: "bar-warm" },
    { label: "Cold (0–49)", count: data.leads.cold, cls: "bar-cold" },
    { label: "Awaiting score", count: data.leads.unscored, cls: "bar-unscored" },
  ];

  return (
    <>
      <section className="panel" aria-labelledby="kpi-heading">
        <div className="overview-header">
          <h2 id="kpi-heading">Workspace overview</h2>
          <div className="inline">
            <button type="button" onClick={() => navigate("leads")}>Add lead</button>
            <button type="button" className="primary" onClick={() => navigate("assistant")}>
              Open AI Assistant
            </button>
          </div>
        </div>
        <dl className="lead-funnel kpi-grid">
          <div>
            <dt>Total leads</dt>
            <dd>{data.leads.total}</dd>
            <small>{data.leads.consented} opted in</small>
          </div>
          <div>
            <dt>Hot leads</dt>
            <dd>{data.leads.hot}</dd>
            <small>
              {data.leads.avg_score !== null ? `Avg score ${data.leads.avg_score}/100` : "No scores yet"}
            </small>
          </div>
          <div>
            <dt>Pending approvals</dt>
            <dd>{data.pending_approvals.length}</dd>
            <small>Human review queue</small>
          </div>
          <div>
            <dt>Workflow runs</dt>
            <dd>{totalRuns}</dd>
            <small>{completedRuns} completed</small>
          </div>
          <div>
            <dt>AI calls</dt>
            <dd>{data.ai_usage.total_calls}</dd>
            <small>
              {data.ai_usage.avg_latency_ms !== null
                ? `${data.ai_usage.avg_latency_ms} ms avg`
                : "No calls recorded"}
            </small>
          </div>
          <div>
            <dt>Live support</dt>
            <dd>{data.support.live_open}</dd>
            <small>{data.support.live_resolved} resolved</small>
          </div>
        </dl>
      </section>

      <div className="overview-columns">
        <section className="panel" aria-labelledby="score-dist-heading">
          <h2 id="score-dist-heading">Lead qualification analytics</h2>
          {data.leads.total === 0 ? (
            <p>No leads yet. Queue or import leads to view score distribution.</p>
          ) : (
            <ul className="metric-bars">
              {bands.map((band) => {
                const pct = Math.round((band.count / totalLeads) * 100);
                return (
                  <li key={band.label}>
                    <div className="metric-bar-head">
                      <span>{band.label}</span>
                      <span>
                        {band.count} ({pct}%)
                      </span>
                    </div>
                    <div className="metric-bar-track" aria-hidden="true">
                      <div className={`metric-bar-fill ${band.cls}`} style={{ width: `${pct}%` }} />
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className="panel" aria-labelledby="health-heading">
          <h2 id="health-heading">Providers & integration health</h2>
          <ul className="member-list">
            {data.providers.map((provider) => (
              <li key={provider.provider} className="member">
                <div>
                  <strong>{provider.provider === "openai" ? "OpenAI" : "Ollama"}</strong>
                  <p>{provider.endpoint ?? "Endpoint not configured"}</p>
                </div>
                <span className="badge">{provider.status}</span>
              </li>
            ))}
            <li className="member">
              <div>
                <strong>Slack delivery</strong>
                <p>{data.integrations.slack_configured ? "Credentials present" : "Not configured"}</p>
              </div>
              <span className="badge">
                {data.integrations.delivery_authorized && data.integrations.slack_enabled
                  ? "Enabled"
                  : "Safeguarded / Off"}
              </span>
            </li>
            <li className="member">
              <div>
                <strong>Email (SMTP)</strong>
                <p>{data.integrations.smtp_configured ? "SMTP host present" : "Not configured"}</p>
              </div>
              <span className="badge">
                {data.integrations.delivery_authorized && data.integrations.email_enabled
                  ? "Enabled"
                  : "Safeguarded / Off"}
              </span>
            </li>
          </ul>
          <button type="button" onClick={() => navigate("providers")}>
            Manage providers
          </button>
        </section>
      </div>

      <div className="overview-columns">
        <section className="panel" aria-labelledby="notifications-heading">
          <h2 id="notifications-heading">
            Notification center <span className="badge">{data.pending_approvals.length}</span>
          </h2>
          {data.pending_approvals.length === 0 ? (
            <p>No pending approvals. All workflow checkpoints are clear.</p>
          ) : (
            <ul className="member-list">
              {data.pending_approvals.map((item) => (
                <li key={item.approval_id} className="member">
                  <div>
                    <strong>
                      {item.lead_name
                        ? `${item.lead_name} (${item.lead_company})`
                        : labelFor(item.workflow)}
                    </strong>
                    <p>
                      Revision {item.revision} · {new Date(item.created_at).toLocaleString()}
                    </p>
                  </div>
                  <button type="button" onClick={() => openRun(item.run_id)}>
                    Review
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel" aria-labelledby="activity-heading">
          <h2 id="activity-heading">Recent activity</h2>
          {data.recent_activity.length === 0 ? (
            <p>No audit activity recorded yet.</p>
          ) : (
            <ul className="member-list">
              {data.recent_activity.slice(0, 8).map((item) => (
                <li key={item.id} className="member">
                  <div>
                    <strong>{labelFor(item.event)}</strong>
                    <p>
                      {item.note ? `${item.note} · ` : ""}
                      {new Date(item.created_at).toLocaleString()}
                    </p>
                  </div>
                  <button type="button" onClick={() => openRun(item.run_id)}>
                    Open
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}
