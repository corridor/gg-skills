import { act, render } from "@testing-library/react";
import { settledCut } from "./AnswerColumn";
import { rehypePrismTail } from "./Markdown";
import { prismLook, SETTLE_MS } from "./reveal";
import { Typed } from "./Typed";

function allowMotion() {
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} })),
  );
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("without motion allowed, text shows at once with nothing animated", () => {
  const { container } = render(<Typed text="Hello world" animate />);
  expect(container.textContent).toBe("Hello world");
  expect(container.querySelectorAll("span")).toHaveLength(0);
});

test("new text is written letter by letter, and each letter settles to plain text once", () => {
  allowMotion();
  vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] });
  const { container } = render(<Typed text="Hello world, this is a test." animate />);
  expect(container.textContent).toBe("");

  act(() => vi.advanceTimersByTime(100));
  const partial = container.textContent ?? "";
  expect(partial.length).toBeGreaterThan(0);
  expect(partial.length).toBeLessThan(28);
  expect("Hello world, this is a test.".startsWith(partial)).toBe(true);
  // the newest letters are still settling
  expect(container.querySelectorAll("span").length).toBeGreaterThan(0);

  act(() => vi.advanceTimersByTime(1000 + SETTLE_MS));
  expect(container.textContent).toBe("Hello world, this is a test.");
  expect(container.querySelectorAll("span")).toHaveLength(0);
});

test("text that was already there when it mounted is not animated", () => {
  allowMotion();
  const { container } = render(<Typed text="Old line" animate={false} />);
  expect(container.textContent).toBe("Old line");
  expect(container.querySelectorAll("span")).toHaveLength(0);
});

test("a letter starts faint and blurred, and ends sharp in its own colour", () => {
  const start = prismLook(0);
  expect(start.opacity).toBe(0);
  expect(start.filter).toMatch(/^blur/);
  const end = prismLook(SETTLE_MS);
  expect(end).toEqual({ color: "currentColor", opacity: 1, filter: "none" });
});

test("splits only at blank lines outside code fences and math, up to the settled part", () => {
  const text = "One.\n\nTwo.\n\n```\na\n\nb\n```\n\nThree.";
  expect(settledCut(text, 3)).toBe(0);
  expect(settledCut(text, 6)).toBe(6);
  // the blank line inside the fence is skipped
  expect(settledCut(text, 18)).toBe(12);
  expect(settledCut(text, text.length)).toBe(text.indexOf("Three."));
});

test("styles the newest rendered letters, leaving earlier text and math alone", () => {
  const tree = {
    type: "root" as const,
    children: [
      {
        type: "element" as const,
        tagName: "p",
        properties: {},
        children: [
          { type: "text" as const, value: "Hi " },
          {
            type: "element" as const,
            tagName: "span",
            properties: { className: ["katex"] },
            children: [{ type: "text" as const, value: "x" }],
          },
          { type: "text" as const, value: " there" },
        ],
      },
    ],
  };
  rehypePrismTail([500, 100])(tree);
  const p = tree.children[0];
  const values = p.children.map((c) => (c.type === "text" ? c.value : c.tagName));
  expect(values).toEqual(["Hi ", "span", " the", "span", "span"]);
  const katex = p.children[1];
  expect(katex.type === "element" && katex.children[0]).toEqual({ type: "text", value: "x" });
});
