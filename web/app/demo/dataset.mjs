/**
 * Deterministic 5,000-record synthetic dataset across 6 demo workspaces.
 * Covers leads (2,500), support/operations problems (1,500), and workflow runs (1,000).
 */

export const DEMO_WORKSPACES = [
  { id: "ws-apex", name: "Apex Cloud Ops", industry: "Cloud SaaS", plan: "Enterprise" },
  { id: "ws-meridian", name: "Meridian FinTech", industry: "Payments", plan: "Enterprise" },
  { id: "ws-helios", name: "Helios HealthTech", industry: "Healthcare", plan: "Growth" },
  { id: "ws-vanguard", name: "Vanguard Logistics", industry: "Supply Chain", plan: "Enterprise" },
  { id: "ws-cobalt", name: "Cobalt Security", industry: "Cybersecurity", plan: "Scale" },
  { id: "ws-aurora", name: "Aurora Commerce", industry: "B2B Retail", plan: "Growth" },
];

const FIRST_NAMES = [
  "Morgan", "Sam", "Elena", "Marcus", "Priya", "Devon", "Aria", "Liam",
  "Nadia", "Julian", "Zoe", "Kiran", "Hannah", "Omar", "Clara", "Noah",
];
const LAST_NAMES = [
  "Ellis", "Rivera", "Vance", "Chen", "Patel", "Brooks", "Nair", "Kowalski",
  "Hassan", "Mercer", "Alvarez", "Sinha", "Lindqvist", "Okafor", "Bennett", "Sato",
];
const COMPANIES = [
  "Northstar Labs", "Kestrel Systems", "Redwood Dynamics", "Bluefin Data",
  "Ironclad Freight", "Solstice Bio", "Crestline Capital", "Harborline AI",
  "Vertex Robotics", "Quarry Analytics", "Stratos Cloud", "Beacon Retail",
];
const SOURCES = ["form", "csv", "webhook"];
const LEAD_STATUSES = ["completed", "waiting_approval", "needs_review", "delivery_issue", "queued"];

const PROBLEM_TEMPLATES = [
  {
    category: "Lead Scoring",
    title: "Explain qualification score drop",
    humanRequired: false,
    aiAction: "Computed deterministic factor breakdown (Fit 40, Budget 25, Timing 20, Specificity 15).",
  },
  {
    category: "CSV & Deduplication",
    title: "Batch CSV import duplicate email check",
    humanRequired: false,
    aiAction: "Matched existing workspace email and preserved prior consent record.",
  },
  {
    category: "Human Approval",
    title: "Self-approval blocked on revised draft",
    humanRequired: true,
    aiAction: "Flagged for second-person Manager/Admin review per separation-of-duties policy.",
  },
  {
    category: "Delivery Reconciliation",
    title: "Uncertain SMTP handoff timeout",
    humanRequired: true,
    aiAction: "Held outbox item in needs_review; requires provider receipt evidence before retry.",
  },
  {
    category: "Security & Access",
    title: "Prompt injection attempt in lead notes",
    humanRequired: true,
    aiAction: "Blocked untrusted instruction attempting to bypass approval and masked payload.",
  },
  {
    category: "Consent & Compliance",
    title: "Opt-out received prior to follow-up",
    humanRequired: false,
    aiAction: "Halted scheduled email delivery immediately upon consent re-verification.",
  },
  {
    category: "Webhook & Integration",
    title: "HMAC webhook signature timestamp skew",
    humanRequired: false,
    aiAction: "Rejected stale >300s signature and logged audit event without creating duplicate.",
  },
  {
    category: "Support Escalation",
    title: "Customer requested billing refund & role change",
    humanRequired: true,
    aiAction: "Escalated sensitive financial/permission request to human operator queue.",
  },
];

/**
 * Generates 2,500 synthetic leads, 1,500 synthetic problems, and 1,000 workflow runs.
 */
export function buildDemoDataset() {
  const leads = [];
  for (let i = 0; i < 2500; i += 1) {
    const ws = DEMO_WORKSPACES[i % DEMO_WORKSPACES.length];
    const first = FIRST_NAMES[i % FIRST_NAMES.length];
    const last = LAST_NAMES[(i * 7) % LAST_NAMES.length];
    const company = `${COMPANIES[(i * 3) % COMPANIES.length]} ${Math.floor(i / 12) + 1}`;
    const fit = i % 5 !== 0;
    const budget = i % 3 !== 0;
    const timing = i % 4 !== 0;
    const specificity = i % 2 === 0;
    const score =
      (fit ? 40 : 0) + (budget ? 25 : 0) + (timing ? 20 : 0) + (specificity ? 15 : 0);
    const band = score >= 75 ? "Hot" : score >= 50 ? "Warm" : "Cold";
    const consent = i % 6 !== 0;
    const status = LEAD_STATUSES[i % LEAD_STATUSES.length];
    leads.push({
      id: `lead-${i + 1}`,
      workspaceId: ws.id,
      workspaceName: ws.name,
      name: `${first} ${last}`,
      email: `${first.toLowerCase()}.${last.toLowerCase()}.${i + 1}@example.org`,
      company,
      source: SOURCES[i % SOURCES.length],
      score,
      band,
      consent,
      status,
      factors: { fit, budget, timing, specificity },
      notes:
        band === "Hot"
          ? "Confirmed Q2 budget and immediate rollout timeline for 50+ seats."
          : band === "Warm"
            ? "Evaluating vendor fit; budget review scheduled next month."
            : "Early exploratory inquiry with no confirmed timeline.",
    });
  }

  const problems = [];
  for (let i = 0; i < 1500; i += 1) {
    const ws = DEMO_WORKSPACES[(i * 5) % DEMO_WORKSPACES.length];
    const tpl = PROBLEM_TEMPLATES[i % PROBLEM_TEMPLATES.length];
    const resolved = !tpl.humanRequired && i % 3 !== 0;
    problems.push({
      id: `prob-${i + 1}`,
      workspaceId: ws.id,
      workspaceName: ws.name,
      category: tpl.category,
      title: `${tpl.title} (#${i + 1})`,
      handling: tpl.humanRequired ? "Human Review Required" : "AI Auto-Triaged",
      status: resolved ? "Resolved" : tpl.humanRequired ? "Awaiting Human" : "In Progress",
      aiAction: tpl.aiAction,
      priority: tpl.humanRequired ? "High" : i % 2 === 0 ? "Medium" : "Low",
    });
  }

  const workflows = [];
  for (let i = 0; i < 1000; i += 1) {
    const ws = DEMO_WORKSPACES[(i * 3) % DEMO_WORKSPACES.length];
    const lead = leads[i % leads.length];
    const status =
      i % 4 === 0
        ? "waiting_approval"
        : i % 5 === 0
          ? "needs_review"
          : i % 7 === 0
            ? "blocked"
            : "completed";
    workflows.push({
      id: `run-${i + 1}`,
      workspaceId: ws.id,
      workspaceName: ws.name,
      workflow: i % 3 === 0 ? "workspace-note" : "lead-qualification",
      leadName: lead.name,
      company: lead.company,
      score: lead.score,
      status,
      draftSubject: `Following up on your ${ws.industry} inquiry`,
      draftBody: `Hello ${lead.name}, thank you for contacting ${ws.name}. Would you like to schedule a 15-minute review?`,
    });
  }

  return { leads, problems, workflows };
}
