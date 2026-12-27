"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, type Workspace } from "./api-client";

type Kind = "ollama" | "openai";
type ProviderState = {
  provider: Kind; status: string; endpoint: string | null; version: number | null;
  has_credential: boolean; input_usd_per_million: string | null; output_usd_per_million: string | null;
};
type Model = { id: string; capabilities: string[] };
type Trace = {
  id: string; provider: Kind; model: string; status: string; model_revision: string | null;
  config_version: number; started_at: string; error_code: string | null;
  first_token_ms: number | null; latency_ms: number | null;
  input_tokens: number | null; output_tokens: number | null; estimated_cost_usd: string | null;
};
type Check = { status: string; message: string; model_count: number | null; models?: Model[] | null };

const names: Record<Kind, string> = { ollama: "Ollama", openai: "OpenAI" };
const kinds = ["ollama", "openai"] as const;
const message = (error: unknown) => error instanceof Error ? error.message : "The request failed.";

export function Providers({ workspace, csrf }: { workspace: Workspace; csrf: string }) {
  const root = `/workspaces/${workspace.id}`;
  const [states, setStates] = useState<ProviderState[]>([]);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [traceLoaded, setTraceLoaded] = useState(false);
  const [models, setModels] = useState<Partial<Record<Kind, Model[]>>>({});
  const [checks, setChecks] = useState<Partial<Record<Kind, Check>>>({});
  const [active, setActive] = useState<Kind>("ollama");
  const [busy, setBusy] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const [status, setStatus] = useState("");
  const stream = useRef<AbortController | null>(null);
  const admin = workspace.role === "Admin";

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    Promise.all([
      Promise.all(kinds.map((kind) => api<ProviderState>(`${root}/providers/${kind}`, { signal }))),
      api<Trace[]>(`${root}/provider-tests/traces`, { signal }),
    ]).then(([settings, entries]) => {
      setStates(settings);
      setTraces(entries);
      setTraceLoaded(true);
    }).catch((failure) => {
      if (!signal.aborted) setError(message(failure));
    });
    return () => { controller.abort(); stream.current?.abort(); };
  }, [root]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setStatus("");
    try { await action(); }
    catch (failure) { setError(message(failure)); }
    finally { setBusy(false); }
  }

  async function save(form: HTMLFormElement, provider: Kind, enabled: boolean) {
    const fields = new FormData(form);
    await run(async () => {
      const updated = await api<ProviderState>(`${root}/providers/${provider}`, {
        method: "PUT", csrf, body: {
          enabled,
          api_key: enabled ? fields.get("api_key") || null : null,
          input_usd_per_million: fields.get("input_rate") || null,
          output_usd_per_million: fields.get("output_rate") || null,
        },
      });
      setStates((current) => current.map((item) => item.provider === provider ? updated : item));
      const password = form.elements.namedItem("api_key");
      if (password instanceof HTMLInputElement) password.value = "";
      setModels((current) => ({ ...current, [provider]: undefined }));
      setChecks((current) => ({ ...current, [provider]: undefined }));
      setStatus(`${names[provider]} settings saved.`);
    });
  }

  async function check(provider: Kind) {
    await run(async () => {
      const check = await api<Check>(`${root}/providers/${provider}/test`, { method: "POST", csrf });
      setChecks((current) => ({ ...current, [provider]: check }));
      if (check.status === "Connected") {
        const entries = check.models ?? await api<Model[]>(`${root}/providers/${provider}/models`);
        setModels((current) => ({ ...current, [provider]: entries }));
        setActive(provider);
      } else {
        setModels((current) => ({ ...current, [provider]: undefined }));
      }
    });
  }

  async function test(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const other = active === "ollama" ? "openai" : "ollama";
    const fallback = form.get("fallback");
    setResult("");
    await run(async () => {
      const controller = new AbortController();
      stream.current = controller;
      setStreaming(true);
      try {
        const res = await fetch(`/api/v1${root}/provider-tests/stream`, {
          method: "POST", signal: controller.signal, cache: "no-store",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
          body: JSON.stringify({
            provider: active, model: form.get("model"), prompt: form.get("prompt"),
            fallback: fallback ? { provider: other, model: fallback } : null,
          }),
        });
        if (!res.ok || !res.body) {
          const body = await res.json().catch(() => ({}));
          throw new Error(body.detail ?? "Could not start the provider check.");
        }
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        let finished = false;
        while (true) {
          const item = await reader.read();
          if (item.done) break;
          buffer += item.value;
          const events = buffer.split("\n\n");
          buffer = events.pop() ?? "";
          for (const record of events) {
            const [eventLine, dataLine] = record.split("\n");
            const name = eventLine?.slice(7);
            if (!dataLine?.startsWith("data: ")) continue;
            const data = JSON.parse(dataLine.slice(6));
            if (name === "delta") setResult((text) => text + data.text);
            if (name === "fallback") setStatus(`Trying ${names[data.provider as Kind]}.`);
            if (name === "attempt") setTraces((current) => [data as Trace, ...current].slice(0, 50));
            if (name === "error") throw new Error(data.message);
            if (name === "done") finished = true;
          }
        }
        if (!finished) throw new Error("The stream closed before the provider check finished.");
        setStatus("Provider check complete.");
      } finally {
        controller.abort();
        stream.current = null;
        setStreaming(false);
        const entries = await api<Trace[]>(`${root}/provider-tests/traces`).catch(() => null);
        if (entries) setTraces(entries);
      }
    });
  }

  const streamModels = (kind: Kind) => (models[kind] ?? []).filter(
    (model) => model.capabilities.includes("stream"),
  );
  const fallbackModels = streamModels(active === "ollama" ? "openai" : "ollama");

  return <>
    {error && <p className="error" role="alert">{error}</p>}
    {status && <p className="feedback" role="status">{status}</p>}
    {states.length === 0 && !error && <p role="status">Loading provider settings…</p>}
    {states.map((item) => <section className="panel" key={item.provider}>
      <div className="page-title"><h2>{names[item.provider]}</h2>
        <span className="badge">{checks[item.provider]?.status ?? item.status}</span>
      </div>
      {checks[item.provider] && <p>{checks[item.provider]?.message}</p>}
      {admin && <form className="stack" onSubmit={(event) => {
        event.preventDefault();
        void save(event.currentTarget, item.provider, true);
      }}>
        {item.provider === "openai" && <div className="provider-fields">
          <label>API key<input type="password" name="api_key" autoComplete="new-password"
            placeholder={item.has_credential ? "Key stored. Enter a replacement to rotate it." : ""}
            maxLength={512} /></label>
          <label>Input USD per million tokens<input name="input_rate" type="number" min="0" step="0.000001"
            defaultValue={item.input_usd_per_million ?? ""} /></label>
          <label>Output USD per million tokens<input name="output_rate" type="number" min="0" step="0.000001"
            defaultValue={item.output_usd_per_million ?? ""} /></label>
        </div>}
        {item.provider === "ollama" && <p>{item.endpoint ?? "A deployment administrator must configure the local endpoint."}</p>}
        <div className="inline provider-actions">
          <button className="primary" disabled={busy || !item.endpoint}>
            {item.status === "Configured" ? "Save settings" : `Enable ${names[item.provider]}`}
          </button>
          {item.status === "Configured" && <>
            <button type="button" disabled={busy} onClick={() => void check(item.provider)}>Test connection</button>
            <button type="button" disabled={busy} onClick={(event) => {
              const form = event.currentTarget.form;
              if (form) void save(form, item.provider, false);
            }}>Disconnect</button>
          </>}
        </div>
      </form>}
      {models[item.provider] && <ul className="provider-models">
        {models[item.provider]?.filter((model) => model.capabilities.length).map((model) =>
          <li key={model.id}><strong>{model.id}</strong> <small>{model.capabilities.join(", ")}</small></li>)}
        {!models[item.provider]?.some((model) => model.capabilities.length) && <li>No models with declared capabilities.</li>}
      </ul>}
    </section>)}
    {admin && kinds.some((kind) => streamModels(kind).length) && <section className="panel">
      <h2>Stream test</h2>
      <form className="stack" onSubmit={test}>
        <div className="provider-fields">
          <label>Provider<select value={active} onChange={(event) => setActive(event.target.value as Kind)}>
            {kinds.filter((kind) => streamModels(kind).length).map((kind) =>
              <option key={kind} value={kind}>{names[kind]}</option>)}
          </select></label>
          <label>Model<select name="model" key={active} required>
            {streamModels(active).map((entry) => <option key={entry.id}>{entry.id}</option>)}
          </select></label>
          {fallbackModels.length > 0 && <label>Fallback model<select name="fallback" key={active} defaultValue="">
            <option value="">Disabled</option>
            {fallbackModels.map((entry) => <option key={entry.id}>{entry.id}</option>)}
          </select></label>}
        </div>
        <label>Test prompt<textarea name="prompt" required maxLength={1200}
          defaultValue="Reply in one short sentence: what does a workspace role control?" /></label>
        <div className="inline">
          <button className="primary" disabled={busy || !streamModels(active).length}>Run stream test</button>
          {streaming && <button type="button" onClick={() => stream.current?.abort()}>Cancel</button>}
        </div>
      </form>
      {result && <pre className="provider-result" aria-label="Model response">{result}</pre>}
    </section>}
    <section className="panel">
      <h2>Provider traces</h2>
      {traceLoaded && traces.length === 0 && <p>No provider attempts recorded.</p>}
      {traces.length > 0 && <ul className="member-list">{traces.map((trace) => <li className="member" key={trace.id}>
        <div><strong>{names[trace.provider]} · {trace.model}</strong>
          <p>{new Date(trace.started_at).toLocaleString()} · Config {trace.config_version}</p>
          <p>{trace.input_tokens ?? "—"} input · {trace.output_tokens ?? "—"} output · {
            trace.latency_ms == null ? "Latency unavailable" : `${trace.latency_ms} ms`
          } · {trace.estimated_cost_usd == null ? "Cost unavailable" : `$${trace.estimated_cost_usd} estimated`}</p>
        </div>
        <span className="badge">{trace.status}{trace.error_code ? ` · ${trace.error_code}` : ""}</span>
      </li>)}</ul>}
    </section>
  </>;
}
