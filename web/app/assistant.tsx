"use client";

import { type FormEvent, useEffect, useState } from "react";
import { api, type Workspace } from "./api-client";

type AssistantMode =
  | "summarize_leads"
  | "explain_score"
  | "draft_outreach"
  | "workflow_recommendations"
  | "pipeline_analytics"
  | "general_qa";

type LeadOption = {
  id: string;
  name: string;
  company: string;
  score: number | null;
  score_band: string;
};

type AssistantReply = {
  answer: string;
  source: "ai_provider" | "grounded_fallback";
  provider: string | null;
  model: string | null;
  notice: string | null;
  requires_human_approval: boolean;
  injection_flagged: boolean;
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
};

type ThreadEntry = {
  id: string;
  question: string;
  mode: AssistantMode;
  reply: AssistantReply;
};

const presets: { mode: AssistantMode; label: string; prompt: string }[] = [
  { mode: "summarize_leads", label: "Summarize leads", prompt: "Summarize the leads in this workspace." },
  { mode: "pipeline_analytics", label: "Analyze pipeline", prompt: "Analyze pipeline performance and conversion rates." },
  { mode: "workflow_recommendations", label: "Recommend workflows", prompt: "What workflow or approval actions should we take next?" },
  { mode: "explain_score", label: "Explain lead score", prompt: "Explain the score breakdown for the selected lead." },
  { mode: "draft_outreach", label: "Draft outreach", prompt: "Draft a polite follow-up outreach email for the selected lead." },
];

export function Assistant({
  workspace,
  csrf,
  navigate,
}: {
  workspace: Workspace;
  csrf: string;
  navigate?: (section: "leads" | "workflows" | "providers") => void;
}) {
  const [leads, setLeads] = useState<LeadOption[]>([]);
  const [mode, setMode] = useState<AssistantMode>("summarize_leads");
  const [leadId, setLeadId] = useState("");
  const [providerChoice, setProviderChoice] = useState<"" | "openai" | "ollama">("");
  const [question, setQuestion] = useState("Summarize the leads in this workspace.");
  const [thread, setThread] = useState<ThreadEntry[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copiedId, setCopiedId] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api<LeadOption[]>(`/workspaces/${workspace.id}/leads`, { signal: controller.signal })
      .then(setLeads)
      .catch(() => {});
    return () => controller.abort();
  }, [workspace.id]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const history = thread.slice(-3).flatMap((entry) => [
        { role: "user" as const, content: entry.question.slice(0, 600) },
        { role: "assistant" as const, content: entry.reply.answer.slice(0, 600) },
      ]);
      const target =
        providerChoice === "openai"
          ? { provider: "openai", model: "gpt-4.1-mini" }
          : providerChoice === "ollama"
            ? { provider: "ollama", model: "smollm2:135m-instruct-q4_0" }
            : null;
      const result = await api<AssistantReply>(`/workspaces/${workspace.id}/assistant/query`, {
        method: "POST",
        csrf,
        body: {
          mode,
          question,
          lead_id: leadId || null,
          target,
          history,
        },
      });
      setThread((prev) => [
        ...prev,
        { id: `${Date.now()}-${prev.length}`, question, mode, reply: result },
      ]);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Assistant request failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <section className="panel" aria-labelledby="assistant-heading">
        <div className="overview-header">
          <h2 id="assistant-heading">NovaPryx AI Assistant</h2>
          {thread.length > 0 && (
            <button type="button" onClick={() => setThread([])}>
              Clear conversation
            </button>
          )}
        </div>
        <p>
          Ask questions about workspace leads, scoring criteria, and workflow performance.
          Outreach drafts are never sent automatically and always require human approval.
        </p>
        <div className="inline" role="group" aria-label="Quick prompts">
          {presets.map((preset) => (
            <button
              key={preset.mode}
              type="button"
              aria-pressed={mode === preset.mode}
              onClick={() => {
                setMode(preset.mode);
                setQuestion(preset.prompt);
              }}
            >
              {preset.label}
            </button>
          ))}
        </div>
        <form className="stack" onSubmit={submit}>
          <div className="provider-fields">
            <label>
              Mode
              <select
                value={mode}
                onChange={(event) => setMode(event.target.value as AssistantMode)}
              >
                <option value="summarize_leads">Summarize leads</option>
                <option value="pipeline_analytics">Pipeline analytics</option>
                <option value="workflow_recommendations">Workflow recommendations</option>
                <option value="explain_score">Explain lead score</option>
                <option value="draft_outreach">Draft outreach (Operator+)</option>
                <option value="general_qa">General workspace Q&amp;A</option>
              </select>
            </label>
            <label>
              Lead context (optional)
              <select value={leadId} onChange={(event) => setLeadId(event.target.value)}>
                <option value="">All workspace leads</option>
                {leads.map((lead) => (
                  <option key={lead.id} value={lead.id}>
                    {lead.name} · {lead.company} ({lead.score ?? "pending"})
                  </option>
                ))}
              </select>
            </label>
            <label>
              AI provider
              <select
                value={providerChoice}
                onChange={(event) =>
                  setProviderChoice(event.target.value as "" | "openai" | "ollama")
                }
              >
                <option value="">Auto (Configured provider)</option>
                <option value="openai">OpenAI (gpt-4.1-mini)</option>
                <option value="ollama">Ollama (smollm2:135m)</option>
              </select>
            </label>
          </div>
          <label>
            Question or instruction
            <textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              required
              minLength={2}
              maxLength={800}
            />
          </label>
          <div className="inline">
            <button className="primary" disabled={busy}>
              {busy ? "Analyzing…" : "Ask assistant"}
            </button>
            {navigate && (
              <button type="button" onClick={() => navigate("providers")}>
                Configure AI providers
              </button>
            )}
          </div>
        </form>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </section>

      {thread.map((entry) => (
        <section key={entry.id} className="panel assistant-message" aria-live="polite">
          <div className="overview-header">
            <strong>You: {entry.question}</strong>
            <span className="badge">
              {entry.reply.source === "ai_provider"
                ? `AI · ${entry.reply.provider}/${entry.reply.model}`
                : "Grounded workspace analytics"}
            </span>
          </div>
          {entry.reply.notice && (
            <p className={entry.reply.injection_flagged ? "error" : ""}>{entry.reply.notice}</p>
          )}
          <pre className="provider-result">{entry.reply.answer}</pre>
          <div className="inline">
            {entry.reply.latency_ms !== null && <small>Latency: {entry.reply.latency_ms} ms</small>}
            {entry.reply.input_tokens !== null && (
              <small>
                Tokens: {entry.reply.input_tokens} in / {entry.reply.output_tokens ?? 0} out
              </small>
            )}
            {entry.reply.requires_human_approval && (
              <small>Human approval required before any external delivery.</small>
            )}
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(entry.reply.answer);
                setCopiedId(entry.id);
              }}
            >
              {copiedId === entry.id ? "Copied" : "Copy response"}
            </button>
            {navigate && (
              <button type="button" onClick={() => navigate("workflows")}>
                Open Workflows
              </button>
            )}
          </div>
        </section>
      ))}
    </>
  );
}
