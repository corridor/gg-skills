/** How the editor colours Python. Monaco's own rules don't tell functions, classes and `self` from other names. */

import type * as Monaco from "monaco-editor";

type Rule = Monaco.languages.IMonarchLanguageRule;

const KEYWORDS =
  "and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield".split(
    " ",
  );
const TYPES = "bool bytes complex dict float frozenset int list object set str tuple".split(" ");

/** The inside of a string: `quote` ends it, and an f-string holds code in braces. */
function inside(quote: string, format: boolean): Rule[] {
  const stop = `\\\\${quote[0]}${format ? "{}" : ""}`;
  const long = quote.length === 3;
  return [
    [new RegExp(quote), "string", "@pop"],
    [/\\./, "string.escape"],
    ...(format
      ? ([
          [/\{\{|\}\}/, "string.escape"],
          [/\{/, "delimiter", "@code"],
        ] as Rule[])
      : []),
    // a short string ends with its line, closed or not
    ...(long ? [] : ([[new RegExp(`[^${stop}]+$`), "string", "@pop"]] as Rule[])),
    [new RegExp(`[^${stop}]+`), "string"],
    [/./, "string"],
  ];
}

const QUOTES = { single: "'", double: '"', singles: "'''", doubles: '"""' };

export const PYTHON: Monaco.languages.IMonarchLanguage = {
  defaultToken: "",
  tokenPostfix: ".python",
  keywords: KEYWORDS,
  types: TYPES,
  constants: ["True", "False", "None", "Ellipsis", "NotImplemented"],
  brackets: [
    { open: "{", close: "}", token: "delimiter" },
    { open: "[", close: "]", token: "delimiter" },
    { open: "(", close: ")", token: "delimiter" },
  ],
  tokenizer: {
    root: [
      [/\s+/, "white"],
      [/#.*$/, "comment"],
      [/(def)(\s+)([A-Za-z_]\w*)/, ["keyword", "white", "function"]],
      [/(class)(\s+)([A-Za-z_]\w*)/, ["keyword", "white", "type"]],
      [/(match|case)(?=\s+[^\s=.,)].*:\s*(#.*)?$)/, "keyword"],
      [/@[A-Za-z_][\w.]*/, "function"],
      // the longer quotes first, or """ would read as an empty string and a stray quote
      ...(["singles", "doubles", "single", "double"] as const).flatMap((name): Rule[] => [
        [new RegExp(`([rR]?[fF]|[fF][rR])${QUOTES[name]}`), "string", `@f_${name}`],
        [new RegExp(`([rRbBuU]|[bB][rR]|[rR][bB])?${QUOTES[name]}`), "string", `@${name}`],
      ]),
      [/(\.)([A-Za-z_]\w*)(?=\s*\()/, ["delimiter", "function"]],
      [/(\.)([A-Za-z_]\w*)/, ["delimiter", "identifier"]],
      [/(self|cls)\b/, "variable.self"],
      [/[A-Z]\w*[a-z]\w*/, { cases: { "@constants": "constant", "@default": "type" } }],
      [
        /[A-Za-z_]\w*(?=\s*\()/,
        { cases: { "@keywords": "keyword", "@types": "type", "@default": "function" } },
      ],
      [/[A-Za-z_]\w*/, { cases: { "@keywords": "keyword", "@types": "type", "@default": "identifier" } }],
      [/0[xXoObB][\da-fA-F_]+/, "number"],
      [/(\d[\d_]*)?\.?\d[\d_]*([eE][+-]?\d+)?[jJ]?/, "number"],
      [/[{}[\]()]/, "@brackets"],
      [/[^\s\w]/, "delimiter"],
    ],
    // code inside an f-string's braces, up to its format
    code: [[/\}/, "delimiter", "@pop"], [/[!:][^{}[\]()]*(?=\})/, "string"], { include: "@root" }],
    single: inside(QUOTES.single, false),
    double: inside(QUOTES.double, false),
    singles: inside(QUOTES.singles, false),
    doubles: inside(QUOTES.doubles, false),
    f_single: inside(QUOTES.single, true),
    f_double: inside(QUOTES.double, true),
    f_singles: inside(QUOTES.singles, true),
    f_doubles: inside(QUOTES.doubles, true),
  },
};
