/** The companies on the rounds page, and the interview each one gives with a codebase. */
export type Company = { name: string; round: string; about: string; minutes: number };

export const COMPANIES: Company[] = [
  {
    name: "Meta",
    round: "AI coding round",
    about: "Fix a bug, add a feature, then make it faster.",
    minutes: 60,
  },
  {
    name: "Google",
    round: "Code comprehension",
    about: "Read unfamiliar code, fix it and extend it.",
    minutes: 60,
  },
  {
    name: "Amazon",
    round: "Online assessment",
    about: "Get an app's failing tests to pass.",
    minutes: 60,
  },
  {
    name: "Stripe",
    round: "Bug squash",
    about: "Find and fix a bug in an open-source project.",
    minutes: 45,
  },
];

export const LATER = ["OpenAI", "Uber", "Netflix", "Apple"];
