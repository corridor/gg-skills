import type { Element, Root, RootContent } from "hast";
import { toText } from "hast-util-to-text";
import bash from "highlight.js/lib/languages/bash";
import css from "highlight.js/lib/languages/css";
import diff from "highlight.js/lib/languages/diff";
import go from "highlight.js/lib/languages/go";
import java from "highlight.js/lib/languages/java";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import python from "highlight.js/lib/languages/python";
import rust from "highlight.js/lib/languages/rust";
import shell from "highlight.js/lib/languages/shell";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";
import { createLowlight } from "lowlight";
import { visit } from "unist-util-visit";

// A short list keeps the bundle small; highlight.js's default set more than doubles it.
const lowlight = createLowlight({
  bash,
  css,
  diff,
  go,
  java,
  javascript,
  json,
  markdown,
  python,
  rust,
  shell,
  sql,
  typescript,
  xml,
  yaml,
});

function language(node: Element): string | undefined {
  const classes = node.properties.className;
  if (!Array.isArray(classes)) return undefined;
  for (const c of classes) {
    if (typeof c === "string" && c.startsWith("language-")) return c.slice("language-".length);
  }
  return undefined;
}

export interface Token {
  text: string;
  className?: string;
}

/** Code without a named language: the few that the game shows. */
function guess(code: string): string {
  if (/^\s*</.test(code)) return "xml";
  return /^\s*(def |class \w+.*:$|from \w+ import|import \w+$)/m.test(code) ? "python" : "javascript";
}

/** Colored code, line by line. */
export function codeLines(code: string, lang?: string): Token[][] {
  const lines: Token[][] = [[]];
  const add = (nodes: RootContent[], className?: string) => {
    for (const node of nodes) {
      if (node.type === "text") {
        node.value.split("\n").forEach((text, i) => {
          if (i) lines.push([]);
          if (text) lines[lines.length - 1].push({ text, className });
        });
      } else if (node.type === "element") {
        add(
          node.children,
          [className, ...((node.properties.className as string[]) ?? [])].filter(Boolean).join(" "),
        );
      }
    }
  };
  add(lowlight.highlight(lang && lowlight.registered(lang) ? lang : guess(code), code).children);
  return lines;
}

/** Rehype plugin: syntax-highlights fenced code blocks whose language is registered above. */
export function rehypeHighlightCode() {
  return (tree: Root) => {
    visit(tree, "element", (node, _index, parent) => {
      if (node.tagName !== "code" || parent?.type !== "element" || parent.tagName !== "pre") return;
      const lang = language(node);
      if (!lang || !lowlight.registered(lang)) return;
      const result = lowlight.highlight(lang, toText(node, { whitespace: "pre" }));
      node.children = result.children as Element["children"];
      const classes = Array.isArray(node.properties.className) ? node.properties.className : [];
      node.properties.className = [...classes, "hljs"];
    });
  };
}
