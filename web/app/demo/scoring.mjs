/** @type {ReadonlyArray<readonly [string, string, number]>} */
export const factors = [
  ["fit", "Confirmed fit", 40],
  ["budget", "Confirmed budget", 25],
  ["timing", "Confirmed timing", 20],
  ["specificity", "Specific requirements", 15],
];

export const examples = [
  { name: "Morgan Ellis", company: "Example Design Studio", qualified: true },
  { name: "Sam Rivera", company: "Example Workshop", qualified: false },
];

/** @param {number} selected */
export function selectLead(selected) {
  return { selected, evidence: examples[selected].qualified ? factors.map(([id]) => id) : [], showReview: false };
}

/** @param {ReturnType<typeof selectLead>} state */
export function scoreLead({ selected, evidence }) {
  const lead = examples[selected];
  const score = factors.reduce((total, [id, , points]) => total + (evidence.includes(id) ? points : 0), 0);
  const band = score >= 75 ? "Hot" : score >= 50 ? "Warm" : "Cold";
  return { lead, score, band, preview: `Hi ${lead.name.split(" ")[0]}, thanks for your interest. Would you like to discuss your requirements?` };
}
