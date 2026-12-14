import { forgetDraft, keepDraft, markSigningIn, returnedDraft } from "./draft";

const draft = { task: "Make a pitch deck", prompt: "Ten slides", mode: "use" as const };

test("a kept draft comes back only from a trip to sign-in, and only once", () => {
  keepDraft(draft);
  expect(returnedDraft()).toBeNull();
  markSigningIn();
  expect(returnedDraft()).toEqual(draft);
  expect(returnedDraft()).toEqual(draft); // reading twice is safe: React may render twice
  forgetDraft();
  markSigningIn();
  expect(returnedDraft()).toBeNull();
});

test("a broken or foreign stored draft is ignored", () => {
  markSigningIn();
  for (const raw of ["{not json", "null", '{"task": 3}', '{"task": "x", "mode": "fly"}']) {
    sessionStorage.setItem("ggskills.draft", raw);
    expect(returnedDraft()).toBeNull();
  }
});
