/**
 * Builds one self-contained HTML document from an answer's page and the files it links to.
 *
 * The preview frame is sandboxed with no origin, and some browsers (embedded webviews, privacy extensions) block
 * every request a frame makes. So instead of letting the page load its styles, scripts and images, the parent
 * fetches them and inlines them: stylesheets as <style>, scripts inline (module imports rewritten to data: URLs),
 * and images and fonts as data: URLs. References to anything outside the answer's files are left alone.
 */

export type Fetchers = {
  text: (path: string) => Promise<string>;
  dataUrl: (path: string) => Promise<string>;
};

const EXTERNAL = /^(?:[a-z][a-z0-9+.-]*:|\/\/|#)/i;

/** The workspace path `ref` points to from the file at `from`, or null if it leaves the workspace or is a URL. */
export function resolvePath(from: string, ref: string): string | null {
  const clean = ref.trim().replace(/[?#].*$/, "");
  if (!clean || EXTERNAL.test(ref.trim())) return null;
  const parts = clean.startsWith("/") ? [] : from.split("/").slice(0, -1);
  for (const seg of clean.replace(/^\/+/, "").split("/")) {
    if (seg === "" || seg === ".") continue;
    if (seg === "..") {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(seg);
  }
  try {
    return parts.map(decodeURIComponent).join("/");
  } catch {
    return parts.join("/");
  }
}

function base64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000)
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

const jsDataUrl = (code: string) => `data:text/javascript;base64,${base64(code)}`;
const cssDataUrl = (css: string) => `data:text/css;base64,${base64(css)}`;

export async function bundlePage(path: string, files: string[], fetch: Fetchers): Promise<string> {
  const have = new Set(files);
  const local = (from: string, ref: string | null | undefined) => {
    const p = ref ? resolvePath(from, ref) : null;
    return p && have.has(p) ? p : null;
  };
  const dataUrls = new Map<string, Promise<string>>();
  const dataUrl = (p: string) => {
    let u = dataUrls.get(p);
    if (!u) {
      u = fetch.dataUrl(p).catch(() => p);
      dataUrls.set(p, u);
    }
    return u;
  };

  async function replaceAsync(text: string, re: RegExp, fn: (m: RegExpExecArray) => Promise<string>) {
    const parts: (string | Promise<string>)[] = [];
    let last = 0;
    for (const m of text.matchAll(re)) {
      parts.push(text.slice(last, m.index), fn(m as RegExpExecArray));
      last = (m.index ?? 0) + m[0].length;
    }
    parts.push(text.slice(last));
    return (await Promise.all(parts)).join("");
  }

  const cssCache = new Map<string, Promise<string>>();
  function css(p: string, seen: Set<string>): Promise<string> {
    let out = cssCache.get(p);
    if (!out) {
      out = fetch.text(p).then((text) => cssText(text, p, new Set([...seen, p])));
      cssCache.set(p, out);
    }
    return out;
  }
  async function cssText(text: string, from: string, seen: Set<string>): Promise<string> {
    // @import "x.css" becomes @import url(data:...) of the processed sheet.
    const imported = await replaceAsync(text, /@import\s+(['"])([^'"]+)\1/g, async (m) => {
      const p = local(from, m[2]);
      return p && !seen.has(p) ? `@import url("${cssDataUrl(await css(p, seen))}")` : m[0];
    });
    return replaceAsync(imported, /url\(\s*(['"]?)([^'")]+)\1\s*\)/g, async (m) => {
      const p = local(from, m[2]);
      if (!p) return m[0];
      if (p.endsWith(".css")) return seen.has(p) ? m[0] : `url("${cssDataUrl(await css(p, seen))}")`;
      return `url("${await dataUrl(p)}")`;
    });
  }

  const jsCache = new Map<string, Promise<string>>();
  function js(p: string, seen: Set<string>): Promise<string> {
    let out = jsCache.get(p);
    if (!out) {
      out = fetch.text(p).then((text) => jsText(text, p, new Set([...seen, p])));
      jsCache.set(p, out);
    }
    return out;
  }
  function jsText(text: string, from: string, seen: Set<string>): Promise<string> {
    // Static `import ... from "./x.js"`, `export ... from`, bare `import "./x.js"` and `import("./x.js")`.
    const re = /(\bfrom\s*|\bimport\s*\(?\s*)(['"])([^'"\n]+)\2/g;
    return replaceAsync(text, re, async (m) => {
      const p = local(from, m[3]);
      if (!p || seen.has(p)) return m[0];
      return `${m[1]}${m[2]}${jsDataUrl(await js(p, seen))}${m[2]}`;
    });
  }

  const html = await fetch.text(path);
  const doc = new DOMParser().parseFromString(html, "text/html");
  const jobs: Promise<void>[] = [];

  for (const link of Array.from(doc.querySelectorAll<HTMLLinkElement>("link[href]"))) {
    const p = local(path, link.getAttribute("href"));
    if (!p) continue;
    const rel = (link.getAttribute("rel") ?? "").toLowerCase();
    if (rel.includes("stylesheet")) {
      jobs.push(
        css(p, new Set()).then((text) => {
          const style = doc.createElement("style");
          const media = link.getAttribute("media");
          if (media) style.setAttribute("media", media);
          style.textContent = text;
          link.replaceWith(style);
        }),
      );
    } else if (rel.includes("modulepreload") || rel.includes("preload")) {
      link.remove();
    } else {
      jobs.push(dataUrl(p).then((u) => link.setAttribute("href", u)));
    }
  }
  for (const script of Array.from(doc.querySelectorAll<HTMLScriptElement>("script"))) {
    const src = script.getAttribute("src");
    const isModule = (script.getAttribute("type") ?? "").toLowerCase() === "module";
    if (src) {
      const p = local(path, src);
      if (!p) continue;
      jobs.push(
        (isModule ? js(p, new Set()) : fetch.text(p)).then((code) => {
          script.removeAttribute("src");
          // A literal </script> in the code would end the inline element early.
          script.textContent = code.replace(/<\/script/gi, "<\\/script");
        }),
      );
    } else if (isModule && script.textContent) {
      jobs.push(
        jsText(script.textContent, path, new Set()).then((code) => {
          script.textContent = code;
        }),
      );
    }
  }
  for (const el of Array.from(doc.querySelectorAll("[src]:not(script), video[poster]"))) {
    for (const attr of ["src", "poster"]) {
      const p = local(path, el.getAttribute(attr));
      if (p) jobs.push(dataUrl(p).then((u) => el.setAttribute(attr, u)));
    }
  }
  for (const style of Array.from(doc.querySelectorAll("style"))) {
    const text = style.textContent ?? "";
    jobs.push(
      cssText(text, path, new Set()).then((t) => {
        style.textContent = t;
      }),
    );
  }
  for (const el of Array.from(doc.querySelectorAll<HTMLElement>("[style]"))) {
    const text = el.getAttribute("style") ?? "";
    if (text.includes("url("))
      jobs.push(cssText(text, path, new Set()).then((t) => el.setAttribute("style", t)));
  }
  await Promise.all(jobs);
  const doctype = /^\s*<!doctype/i.test(html) ? "<!DOCTYPE html>\n" : "";
  return doctype + doc.documentElement.outerHTML;
}
