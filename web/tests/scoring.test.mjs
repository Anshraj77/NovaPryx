import assert from "node:assert/strict";
import { test } from "node:test";
import { factors, scoreLead, selectLead } from "../app/demo/scoring.mjs";
import { buildDemoDataset, DEMO_WORKSPACES } from "../app/demo/dataset.mjs";

for (const [evidence, score, band] of [
  [[], 0, "Cold"], [["fit"], 40, "Cold"], [["fit", "budget"], 65, "Warm"],
  [["fit", "budget", "timing"], 85, "Hot"], [factors.map(([id]) => id), 100, "Hot"],
]) {
  test(`score ${score} is ${band}`, () => {
    const result = scoreLead({ ...selectLead(1), evidence });
    assert.equal(result.score, score);
    assert.equal(result.band, band);
  });
}

test("switching examples synchronizes evidence, score and preview", () => {
  for (const [index, first, expected] of [[0, "Morgan", 100], [1, "Sam", 0], [0, "Morgan", 100]]) {
    const state = selectLead(index);
    const result = scoreLead(state);
    assert.equal(state.showReview, false);
    assert.ok(result.lead.name.startsWith(first));
    assert.ok(result.preview.startsWith(`Hi ${first},`));
    assert.equal(result.score, expected);
  }
});

test("demo dataset generates 5000 records across 6 workspaces", () => {
  const { leads, problems, workflows } = buildDemoDataset();
  assert.equal(DEMO_WORKSPACES.length, 6);
  assert.equal(leads.length, 2500);
  assert.equal(problems.length, 1500);
  assert.equal(workflows.length, 1000);
});
