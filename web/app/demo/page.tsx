"use client";

import Link from "next/link";
import { useState } from "react";

const factors = [
  ["fit", "Confirmed fit", 40],
  ["budget", "Confirmed budget", 25],
  ["timing", "Confirmed timing", 20],
  ["specificity", "Specific requirements", 15],
] as const;

const examples = [
  { name: "Morgan Ellis", company: "Example Design Studio", qualified: true },
  { name: "Sam Rivera", company: "Example Workshop", qualified: false },
];

type Factor = (typeof factors)[number][0];

export default function DemoPage() {
  const [selected, setSelected] = useState(0);
  const [evidence, setEvidence] = useState<readonly Factor[]>(factors.map(([id]) => id));
  const [showReview, setShowReview] = useState(false);
  const score = factors.reduce((total, [id, , points]) => total + (evidence.includes(id) ? points : 0), 0);
  const band = score >= 75 ? "Hot" : score >= 50 ? "Warm" : "Cold";
  const lead = examples[selected];

  function loadExample(index: number) {
    setSelected(index);
    setEvidence(examples[index].qualified ? factors.map(([id]) => id) : []);
    setShowReview(false);
  }

  return <main className="page-body demo-page">
    <header className="stack">
      <Link className="text-link" href="/">NovaPryx sign-in</Link>
      <h1>Lead qualification demo</h1>
      <p>Explore synthetic leads and try the scoring rules. Changes stay on this page and delivery is disabled.</p>
    </header>
    <section className="panel" aria-labelledby="demo-leads">
      <h2 id="demo-leads">Synthetic leads</h2>
      <div className="lead-board">
        {examples.map((example, index) => <button type="button" key={example.name}
          aria-pressed={selected === index} onClick={() => loadExample(index)}>
          {example.name} · {example.company}
        </button>)}
      </div>
    </section>
    <section className="panel" aria-labelledby="demo-score">
      <h2 id="demo-score">Score {lead.name}</h2>
      <fieldset className="stack">
        <legend>Qualification evidence</legend>
        {factors.map(([id, label, points]) => <label className="inline" key={id}>
          <input type="checkbox" checked={evidence.includes(id)} onChange={(event) => {
            setEvidence(event.target.checked ? [...evidence, id] : evidence.filter((factor) => factor !== id));
            setShowReview(false);
          }} />
          {label} ({points} points)
        </label>)}
      </fieldset>
      <output aria-live="polite">Score {score}/100 · {band}</output>
      <button type="button" aria-expanded={showReview} onClick={() => setShowReview(!showReview)}>
        {showReview ? "Hide review walkthrough" : "Show review walkthrough"}
      </button>
      {showReview && <div className="stack">
        <h2>Example approval</h2>
        <p>A reviewer checks the lead evidence and exact follow-up text before approving it.</p>
        <p className="provider-result">Hi {lead.name.split(" ")[0]}, thanks for your interest. Would you like to discuss your requirements?</p>
        <p>Slack and email are disabled in this demo. The scoring exercise uses no AI provider.</p>
      </div>}
    </section>
  </main>;
}
