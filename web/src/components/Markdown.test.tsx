import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

vi.mock("mermaid", () => ({
  default: {
    initialize: vi.fn(),
    parse: vi.fn(async (code: string) => (code.includes("graph") ? { diagramType: "flowchart" } : false)),
    render: vi.fn(async () => ({ svg: '<svg xmlns="http://www.w3.org/2000/svg"><text>A to B</text></svg>' })),
  },
}));

const files = {
  files: ["out/chart.png", "notes.md"],
  url: (p: string) => `/files/${p}`,
  open: vi.fn(),
};

test("shows the answer's own images inline, and opens them on click", async () => {
  render(
    <Markdown text={"![Sales chart](/workspace/out/chart.png)\n\n![missing](nope.png)"} files={files} />,
  );
  const img = screen.getByRole("img", { name: "Sales chart" });
  expect(img).toHaveAttribute("src", "/files/out/chart.png");
  await userEvent.click(img);
  expect(files.open).toHaveBeenCalledWith("out/chart.png");
  // a file the answer didn't make stays a link
  expect(screen.getByRole("link", { name: "missing" })).toBeInTheDocument();
});

test("finds an image by its file name alone", () => {
  render(<Markdown text="![c](chart.png)" files={files} />);
  expect(screen.getByRole("img", { name: "c" })).toHaveAttribute("src", "/files/out/chart.png");
});

test("shows embedded data images but not data documents", () => {
  const png = "data:image/png;base64,iVBORw0KGgo=";
  const { container } = render(<Markdown text={`![dot](${png})\n\n![page](data:text/html,<b>x</b>)`} />);
  expect(screen.getByRole("img", { name: "dot" })).toHaveAttribute("src", png);
  expect(container.querySelectorAll("img")).toHaveLength(1);
});

test("draws svg code blocks as a picture, with the code a click away", async () => {
  render(<Markdown text={'```svg\n<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>\n```'} />);
  const pic = screen.getByRole("img", { name: "SVG drawing" });
  expect(pic.getAttribute("src")).toMatch(/^data:image\/svg\+xml/);
  await userEvent.click(screen.getByRole("button", { name: "Code" }));
  expect(screen.queryByRole("img", { name: "SVG drawing" })).not.toBeInTheDocument();
  expect(screen.getByText(/circle/)).toBeInTheDocument();
});

test("draws mermaid diagrams, and shows the code when it can't", async () => {
  render(<Markdown text={"```mermaid\ngraph TD; A-->B\n```\n\n```mermaid\nnot a diagram\n```"} />);
  const diagram = await screen.findByRole("img", { name: "Diagram" });
  expect(diagram.getAttribute("src")).toMatch(/^data:image\/svg\+xml/);
  expect(await screen.findByText("not a diagram")).toBeInTheDocument();
});

test("previews html code blocks in a frame that can't reach the site", async () => {
  const { container } = render(<Markdown text={"```html\n<h1>Hi</h1><script>1</script>\n```"} />);
  expect(container.querySelector("iframe")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Preview" }));
  const frame = container.querySelector("iframe");
  expect(frame).toHaveAttribute("sandbox", "allow-scripts");
  expect(frame?.getAttribute("srcdoc")).toContain("<h1>Hi</h1>");
});
