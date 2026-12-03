import { bundlePage, resolvePath } from "./bundle";

test("resolves paths within the workspace only", () => {
  expect(resolvePath("site/index.html", "css/a.css?v=2")).toBe("site/css/a.css");
  expect(resolvePath("site/index.html", "../app.js")).toBe("app.js");
  expect(resolvePath("site/index.html", "/root.js")).toBe("root.js");
  expect(resolvePath("index.html", "../../etc")).toBeNull();
  expect(resolvePath("index.html", "https://cdn.example/x.js")).toBeNull();
  expect(resolvePath("index.html", "#top")).toBeNull();
});

test("inlines stylesheets, scripts, module imports and images", async () => {
  const files: Record<string, string> = {
    "index.html":
      '<!doctype html><html><head><link rel="stylesheet" href="styles/main.css"></head>' +
      '<body><img src="logo.png"><script type="module" src="src/app.js"></script>' +
      '<script src="https://cdn.example/lib.js"></script></body></html>',
    "styles/main.css": '@import "tokens.css"; body { background: url(../logo.png); }',
    "styles/tokens.css": ":root { --x: 1 }",
    "src/app.js": 'import { n } from "./util.js";\nconsole.log(n, "</script>");',
    "src/util.js": "export const n = 1;",
  };
  const html = await bundlePage("index.html", [...Object.keys(files), "logo.png"], {
    text: async (p) => files[p],
    dataUrl: async (p) => `data:image/png;base64,${p}`,
  });
  expect(html.startsWith("<!DOCTYPE html>")).toBe(true);
  expect(html).not.toContain('href="styles/main.css"');
  expect(html).toContain('<img src="data:image/png;base64,logo.png">');
  expect(html).toContain('url("data:image/png;base64,logo.png")');
  expect(html).toContain('@import url("data:text/css;base64,');
  expect(html).toContain('from "data:text/javascript;base64,');
  expect(html).toContain("<\\/script>");
  expect(html).not.toContain('src="src/app.js"');
  expect(html).toContain('src="https://cdn.example/lib.js"');
});
