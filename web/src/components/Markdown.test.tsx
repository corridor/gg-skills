import { render, screen } from "@testing-library/react";
import { Markdown } from "./Markdown";

test("renders headings, lists, tables and highlighted code", () => {
  const text = [
    "## Plan",
    "",
    "- **one**",
    "- `two`",
    "",
    "| a | b |",
    "|---|---|",
    "| 1 | 2 |",
    "",
    "```python",
    "def f():",
    '    return "x"',
    "```",
  ].join("\n");
  const { container } = render(<Markdown text={text} />);
  expect(screen.getByRole("heading", { level: 2, name: "Plan" })).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByRole("table")).toBeInTheDocument();
  expect(screen.getByText("python")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
  expect(container.querySelector("pre code .hljs-keyword")?.textContent).toBe("def");
});

test("does not render raw html or remote images, and opens links safely", () => {
  const { container } = render(
    <Markdown
      text={
        "<script>alert(1)</script><b>x</b>\n\n![pixel](https://e.example/p.png)\n\n[docs](https://example.com)"
      }
    />,
  );
  expect(container.querySelector("script, b, img")).toBeNull();
  expect(screen.getByRole("link", { name: "pixel" })).toHaveAttribute("href", "https://e.example/p.png");
  const link = screen.getByRole("link", { name: "docs" });
  expect(link).toHaveAttribute("target", "_blank");
  expect(link.getAttribute("rel")).toContain("noopener");
});

test("highlights common aliases and leaves unknown languages plain", () => {
  const text = "```ts\nconst x = 1;\n```\n\n```elixir\ndefmodule A do end\n```";
  const { container } = render(<Markdown text={text} />);
  const blocks = container.querySelectorAll("pre code");
  expect(blocks[0].querySelector(".hljs-keyword")?.textContent).toBe("const");
  expect(blocks[1].textContent).toBe("defmodule A do end\n");
  expect(blocks[1].querySelector("span")).toBeNull();
});

test("renders inline and display math in both $ and \\( \\) styles", () => {
  const text = "Inline $a^2+b^2=c^2$ and \\(x_1\\).\n\n$$\n\\int_0^1 x\\,dx\n$$\n\n\\[\\frac{1}{2}\\]";
  const { container } = render(<Markdown text={text} />);
  expect(container.querySelectorAll(".katex")).toHaveLength(4);
  expect(container.querySelectorAll(".katex-display")).toHaveLength(2);
});

test("leaves dollar signs in code alone and survives bad TeX", () => {
  const { container } = render(<Markdown text={"`echo \\(x\\)` and $\\frac{1}{$"} />);
  expect(container.querySelector("code")?.textContent).toBe("echo \\(x\\)");
  expect(container.querySelector(".katex-error, .katex")).not.toBeNull();
});
