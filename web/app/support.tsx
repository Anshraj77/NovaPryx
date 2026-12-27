"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { api, type Workspace } from "./api-client";

const states = {
  guidance_ready: "Guidance ready",
  needs_review: "Needs review",
  resolved: "Resolved",
} as const;
type CaseStatus = keyof typeof states;

type SupportCase = {
  id: string;
  created_by: string;
  title: string;
  details: string;
  source: "sample" | "live";
  status: CaseStatus;
  method: "playbook" | "openai" | "ollama" | "manual";
  guidance: string | null;
  review_reason: string | null;
  resolution: string | null;
  created_at: string;
};

type CasePage = {
  records: SupportCase[];
  total: number;
  page_size: number;
  counts: Record<string, number>;
};

export function Support({ workspace, csrf, actor }: { workspace: Workspace; csrf: string; actor: string }) {
  const [cases, setCases] = useState<SupportCase[]>([]);
  const [total, setTotal] = useState(0);
  const [pageSize, setPageSize] = useState(25);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [active, setActive] = useState("");
  const [status, setStatus] = useState<CaseStatus | "all">("all");
  const [search, setSearch] = useState("");
  const [source, setSource] = useState("all");
  const [provider, setProvider] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const caseHeading = useRef<HTMLHeadingElement>(null);
  const root = `/workspaces/${workspace.id}/support`;
  const manager = workspace.role === "Admin" || workspace.role === "Manager";
  const operator = workspace.role !== "Viewer";

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ page: String(page) });
    if (status !== "all") params.set("status", status);
    if (source !== "all") params.set("source", source);
    if (search.trim()) params.set("q", search.trim());
    api<CasePage>(`${root}/case-records?${params.toString()}`, { signal: controller.signal })
      .then((data) => {
        setCases(data.records);
        setTotal(data.total);
        setPageSize(data.page_size);
        setCounts(data.counts);
        setError("");
        setLoading(false);
      })
      .catch((failure: Error) => {
        if (controller.signal.aborted) return;
        if (failure.message === "Not Found") {
          api<SupportCase[]>(`${root}/cases`, { signal: controller.signal })
            .then((rows) => {
              const q = search.trim().toLowerCase();
              const filtered = rows.filter((item) =>
                (status === "all" || item.status === status)
                && (source === "all" || item.source === source)
                && `${item.title} ${item.details}`.toLowerCase().includes(q)
              );
              const statusCounts: Record<string, number> = { all: rows.length };
              for (const row of rows) statusCounts[row.status] = (statusCounts[row.status] ?? 0) + 1;
              setCounts(statusCounts);
              setTotal(filtered.length);
              setPageSize(25);
              setCases(filtered.slice((page - 1) * 25, page * 25));
              setError("");
              setLoading(false);
            })
            .catch((inner: Error) => {
              if (!controller.signal.aborted) { setError(inner.message); setLoading(false); }
            });
          return;
        }
        setError(failure.message);
        setLoading(false);
      });
    return () => controller.abort();
  }, [root, page, status, source, search, refresh]);

  const visible = cases;
  const selected = visible.find((item) => item.id === active) ?? visible[0];
  const allTotal = counts.all ?? cases.length;

  function selectCase(id: string) {
    setActive(id);
    if (window.matchMedia("(max-width: 850px)").matches) {
      requestAnimationFrame(() => caseHeading.current?.focus());
    }
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setNotice("");
    setError("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "The request failed."); }
    finally { setBusy(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const input = new FormData(form);
    await run(async () => {
      const item = await api<SupportCase>(`${root}/cases`, {
        method: "POST", csrf, body: {
          title: input.get("title"), details: input.get("details"),
          ...(provider ? { assistant: { provider, model: String(input.get("model") ?? "").trim() } } : {}),
        },
      });
      setCases((rows) => [item, ...rows]);
      setActive(item.id);
      setStatus("all"); setSource("all"); setSearch("");
      setNotice(`Case added. ${states[item.status]}.`);
      form.reset(); setProvider("");
    });
  }

  async function loadSamples() {
    await run(async () => {
      const response = await api<{ added: number }>(`${root}/samples?count=3500`, { method: "POST", csrf });
      setStatus("all"); setSource("sample"); setSearch(""); setPage(1);
      setRefresh((c) => c + 1);
      setNotice(response.added ? `${response.added.toLocaleString()} support cases added to database.` : "3,500 support cases are already loaded.");
    });
  }

  async function resolve(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    const resolution = new FormData(event.currentTarget).get("resolution");
    await run(async () => {
      const item = await api<SupportCase>(`${root}/cases/${id}/resolve`, { method: "POST", csrf, body: { resolution } });
      setCases((rows) => rows.map((row) => row.id === id ? item : row));
      setRefresh((c) => c + 1);
      setActive(id); setNotice("Resolution recorded.");
    });
  }

  return <section className="stack" aria-labelledby="support-heading">
    <div className="page-title"><h2 id="support-heading">Support dashboard</h2></div>
    <div className="support-counts">
      <button className="case-metric" type="button" aria-pressed={status === "all"} onClick={() => { setStatus("all"); setPage(1); }}>
        <span className="case-metric-label">Total cases</span><strong>{allTotal.toLocaleString()}</strong>
        <span className="case-metric-track" aria-hidden="true"><span style={{ inlineSize: allTotal ? "100%" : "0%" }} /></span>
      </button>
      {Object.entries(states).map(([key, label]) => {
        const count = counts[key] ?? 0;
        return <button key={key} className="case-metric" data-status={key} type="button"
          aria-pressed={status === key} onClick={() => { setStatus(key as CaseStatus); setPage(1); }}>
          <span className="case-metric-label">{label}</span><strong>{count.toLocaleString()}</strong>
          <span className="case-metric-track" aria-hidden="true">
            <span style={{ inlineSize: `${allTotal ? count / allTotal * 100 : 0}%` }} />
          </span>
        </button>;
      })}
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p className="feedback" role="status">{notice}</p>}
    {operator && <details className="panel">
      <summary>New support case</summary>
      <form className="stack" onSubmit={submit}>
        <label>Title<input name="title" minLength={3} maxLength={140} required /></label>
        <label>Describe the issue<textarea name="details" minLength={8} maxLength={2000} required /></label>
        <small>Exclude passwords, access tokens and customer secrets.</small>
        {workspace.role === "Admin" && <label>AI classification when needed<select value={provider} onChange={(event) => setProvider(event.target.value)}>
          <option value="">Use approved playbooks only</option><option value="ollama">Ollama</option><option value="openai">OpenAI</option>
        </select></label>}
        {provider && <>
          <label>Configured model<input name="model" key={provider} required maxLength={180} defaultValue={provider === "ollama" ? "smollm2:135m-instruct-q4_0" : ""} /></label>
          <small>Case text may be sent to the selected provider. The assistant can recommend approved guidance.</small>
        </>}
        <button className="primary" type="submit" disabled={busy}>{busy ? "Working…" : "Submit case"}</button>
      </form>
    </details>}
    <div className="panel support-filters">
      <label>Search cases<input type="search" value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder="Search all cases…" /></label>
      <label>Case source<select value={source} onChange={(event) => { setSource(event.target.value); setPage(1); }}><option value="all">All cases</option><option value="live">Live submissions</option><option value="sample">Sample cases</option></select></label>
      {manager && <button type="button" disabled={busy} onClick={loadSamples}>Load 3,500 support cases</button>}
    </div>
    {loading ? <p role="status">Loading cases…</p> : !selected ? <div className="panel support-empty">
      <p>{cases.length ? "No cases match these filters." : "No support cases yet."}</p>
    </div> : <div className="support-browser">
      <div className="panel support-list" aria-label="Case list">
        {visible.map((item) => <button key={item.id} type="button" aria-pressed={selected.id === item.id} onClick={() => selectCase(item.id)}>
          {item.title}<small className="case-list-meta" data-status={item.status}>{states[item.status]} · {item.source === "sample" ? "Sample" : "Live"}</small>
        </button>)}
        {total > pageSize && <nav className="inline" aria-label="Support case pages">
          <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)}>Prev</button>
          <small>Page {page} / {Math.ceil(total / pageSize)} ({total.toLocaleString()})</small>
          <button type="button" disabled={page * pageSize >= total} onClick={() => setPage(page + 1)}>Next</button>
        </nav>}
      </div>
      <section className="panel" aria-labelledby="case-detail">
        <h2 id="case-detail" ref={caseHeading} tabIndex={-1}>{selected.title}</h2>
        <p className="case-detail-meta">
          <span className="badge" data-status={selected.status}>{states[selected.status]}</span>
          {selected.source === "sample" ? "Synthetic sample" : "Live case"}
        </p>
        <p className="published-note">{selected.details}</p>
        {selected.guidance && <><h3>Recommended steps</h3><p>{selected.guidance}</p><small>Source: {selected.method === "playbook" ? "Approved playbook" : `Approved playbook selected by ${selected.method === "openai" ? "OpenAI" : "Ollama"}`}</small></>}
        {selected.review_reason && selected.status !== "resolved" && <p>{selected.review_reason}</p>}
        {selected.resolution && <><h3>Recorded resolution</h3><p className="published-note">{selected.resolution}</p></>}
        {(selected.status === "guidance_ready" && operator || selected.status === "needs_review" && manager && (selected.source === "sample" || selected.created_by !== actor)) && <form key={selected.id} className="stack" onSubmit={(event) => resolve(event, selected.id)}>
          <label>What resolved this case?<textarea name="resolution" minLength={5} maxLength={2000} required /></label>
          <button type="submit" disabled={busy}>Record resolution</button>
        </form>}
      </section>
    </div>}
  </section>;
}
