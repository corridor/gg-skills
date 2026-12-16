import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import type { Skill } from "../api";
import { LibraryPage } from "./LibraryPage";

const skill = (id: string, name: string, stars: number): Skill => ({
  id,
  name,
  repo: `org/${name}`,
  license: "MIT",
  category: "coding",
  description: `${name} does things`,
  example_tasks: [],
  stars,
  source_url: `https://github.com/org/${name}`,
});
const skills = [skill("s1", "alpha", 203770), skill("s2", "beta", 1)];
const categories = { total: 1739, categories: [{ name: "coding", count: 2 }] };

function Start() {
  const state = useLocation().state as { skill?: Skill } | null;
  return <p>start with {state?.skill?.name}</p>;
}

function renderLibrary(search = vi.fn().mockResolvedValue(skills)) {
  render(
    <MemoryRouter initialEntries={["/library"]}>
      <Routes>
        <Route
          path="library"
          element={<LibraryPage search={search} loadCategories={vi.fn().mockResolvedValue(categories)} />}
        />
        <Route path="/test" element={<Start />} />
      </Routes>
    </MemoryRouter>,
  );
  return search;
}

test("lists skills with stars and a source link", async () => {
  renderLibrary();
  expect(screen.getByRole("heading", { name: "Library" })).toBeInTheDocument();
  expect(await screen.findByText("org/alpha · 204k stars")).toBeInTheDocument();
  expect(screen.getByText("org/beta · 1 star")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Source of alpha on GitHub" })).toHaveAttribute(
    "href",
    "https://github.com/org/alpha",
  );
  expect(await screen.findByPlaceholderText("Search 1,739 skills")).toBeInTheDocument();
});

test("searches by text and filters by category", async () => {
  const search = renderLibrary();
  expect(await screen.findByRole("button", { name: /All\s*1,739/ })).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(
    within(screen.getByRole("group", { name: "Categories" })).getByRole("button", { name: /coding/ }),
  );
  const called = (filters: object) =>
    waitFor(() =>
      expect(search).toHaveBeenLastCalledWith(expect.objectContaining(filters), 0, expect.any(AbortSignal)),
    );
  await called({ q: "", category: "coding", minStars: 0, sort: "popular" });
  await userEvent.type(screen.getByRole("searchbox"), "gam");
  await called({ q: "gam", category: "coding" });
});

test("filters by stars and sorts", async () => {
  const search = renderLibrary();
  await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Stars" }), "1k+ stars");
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Sort by" }), "Most stars");
  await waitFor(() =>
    expect(search).toHaveBeenLastCalledWith(
      { q: "", category: "", minStars: 1000, sort: "stars" },
      0,
      expect.any(AbortSignal),
    ),
  );
});

test("picking a skill opens a new chat with it", async () => {
  renderLibrary();
  await userEvent.click(await screen.findByRole("button", { name: "Try beta" }));
  expect(screen.getByText("start with beta")).toBeInTheDocument();
});
