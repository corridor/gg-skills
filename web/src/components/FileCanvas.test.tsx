import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FileCanvas, withBase } from "./FileCanvas";

const base = { battleId: "b1", side: "a", onSelect: () => {}, onClose: () => {} } as const;

afterEach(() => vi.unstubAllGlobals());

test("previews html in a sandboxed frame and shows its source on demand", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("<h1>Hello</h1>")),
  );
  render(
    <FileCanvas
      {...base}
      path="site/index.html"
      files={["site/index.html"]}
      previewBase="/api/preview/b1/a/9-k"
    />,
  );
  const frame = await screen.findByTitle("Preview of site/index.html");
  expect(frame).toHaveAttribute("sandbox", "allow-scripts");
  expect(frame.getAttribute("srcdoc")).toBe(
    '<html><head><base href="http://localhost:3000/api/preview/b1/a/9-k/site/"></head><body><h1>Hello</h1></body></html>',
  );
  await userEvent.click(screen.getByRole("button", { name: "Code" }));
  expect(await screen.findByText("xml")).toBeInTheDocument();
  expect(screen.queryByTitle("Preview of site/index.html")).not.toBeInTheDocument();
});

test("renders markdown files and closes on Escape", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("# Notes\n\n- one")),
  );
  const onClose = vi.fn();
  render(<FileCanvas {...base} path="README.md" files={["README.md", "app.py"]} onClose={onClose} />);
  expect(await screen.findByRole("heading", { name: "Notes" })).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "File" })).toHaveValue("README.md");
  await userEvent.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalled();
});

test("says so when a file can't be loaded", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("", { status: 404 })),
  );
  render(<FileCanvas {...base} path="app.py" files={["app.py"]} />);
  expect(await screen.findByText("Couldn't load this file.")).toBeInTheDocument();
});

test("withBase puts the base first in head", () => {
  expect(withBase("<html><head><title>x</title></head></html>", "http://h/p/a/index.html")).toBe(
    '<html><head><base href="http://h/p/a/"><title>x</title></head></html>',
  );
});

test("shows a CSV as a table, quoted commas included", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response('name,city\nAda,"London, UK"\n')),
  );
  render(<FileCanvas {...base} path="people.csv" files={["people.csv"]} />);
  expect(await screen.findByRole("columnheader", { name: "city" })).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "London, UK" })).toBeInTheDocument();
});

test("shows a file of an unknown type as text when it is text", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("plain words in a .xyz file")),
  );
  render(<FileCanvas {...base} path="notes.xyz" files={["notes.xyz"]} />);
  expect(await screen.findByText(/plain words in a \.xyz file/)).toBeInTheDocument();
});
