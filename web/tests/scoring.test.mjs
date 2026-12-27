import assert from "node:assert/strict";
import { test } from "node:test";
import { factors, scoreLead, selectLead } from "../app/demo/scoring.mjs";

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
