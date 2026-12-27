"use client";

import Link from "next/link";
import { useState } from "react";
import { examples, factors, scoreLead, selectLead } from "./scoring.mjs";

export default function DemoPage() {
  const [state, setState] = useState(() => selectLead(0));
  const { selected, evidence, showReview } = state;
  const { lead, score, band, preview } = scoreLead(state);

  return <main className="page-body demo-page">
    <header className="stack demo-header">
      <Link className="text-link" href="/">NovaPryx sign-in</Link>
      <h1>Lead qualification demo</h1>
      <p>Explore synthetic leads and try the scoring rules. Changes stay on this page and delivery is disabled.</p>
    </header>
    <section className="panel" aria-labelledby="demo-leads">
      <h2 id="demo-leads">Synthetic leads</h2>
      <div className="demo-leads">
        {examples.map((example, index) => <button type="button" key={example.name}
          className="demo-lead" aria-pressed={selected === index} onClick={() => {
            if (index !== selected) setState(selectLead(index));
          }}>
          <span className="avatar" aria-hidden="true">{example.name.split(" ").map((part) => part[0]).join("")}</span>
          <span><strong>{example.name}</strong><small>{example.company}</small></span>
        </button>)}
      </div>
    </section>
    <section className="panel" aria-labelledby="demo-score">
      <h2 id="demo-score">Score {lead.name}</h2>
      <div className="demo-scoring">
        <fieldset className="stack demo-factors">
          <legend>Qualification evidence</legend>
          {factors.map(([id, label, points]) => <label className="inline" key={id}>
            <input type="checkbox" checked={evidence.includes(id)} onChange={(event) => {
              const checked = event.currentTarget.checked;
              setState((current) => ({ ...current, evidence: checked
                ? [...current.evidence, id] : current.evidence.filter((factor) => factor !== id) }));
            }} />
            {label} ({points} points)
          </label>)}
        </fieldset>
        <div className="demo-score-card" data-band={band}>
          <output aria-live="polite">Score <strong>{score}</strong>/100 · {band}</output>
          <div className="demo-score-track" aria-hidden="true"><span style={{ inlineSize: `${score}%` }} /></div>
        </div>
      </div>
      <button type="button" aria-expanded={showReview} onClick={() => setState((current) => ({ ...current, showReview: !current.showReview }))}>
        {showReview ? "Hide review walkthrough" : "Show review walkthrough"}
      </button>
      {showReview && <div className="stack demo-review">
        <h2>Example approval</h2>
        <p>A reviewer checks the lead evidence and exact follow-up text before approving it.</p>
        <p className="provider-result">{preview}</p>
        <p>Slack and email are disabled in this demo. The scoring exercise uses no AI provider.</p>
      </div>}
    </section>
  </main>;
}
