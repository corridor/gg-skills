/**
 * Reads a PowerPoint file (.pptx) into plain slides the viewer draws: positioned shapes with their fills, lines and
 * text, pictures, tables and charts, with the theme's colours and fonts and what placeholders inherit from their
 * layout and master. Nothing in the file runs: colours are rebuilt from hex digits, fonts from a safe character set,
 * and pictures become object URLs of the file's own image bytes.
 */
import { strFromU8, unzipSync } from "fflate";

/** Slide units: EMU (914400 to the inch). The viewer draws at 96 px to the inch. */
export const EMU_PER_PX = 9525;

export type Run = {
  text: string;
  /** Points. */
  size: number;
  bold: boolean;
  italic: boolean;
  underline: boolean;
  strike: boolean;
  color: string;
  font: string;
  /** A line break, not text. */
  br?: boolean;
  baseline?: number;
};
export type Para = {
  runs: Run[];
  align: "left" | "center" | "right" | "justify";
  /** EMU */
  marL: number;
  indent: number;
  bullet: { char: string; color: string; size: number; font: string } | null;
  /** A multiple of the font's line, or a fixed height in points. */
  line: { pct: number } | { pts: number } | null;
  before: number;
  after: number;
  /** Size of the paragraph's own (empty) line, in points. */
  endSize: number;
};
export type TextBody = {
  paras: Para[];
  anchor: "t" | "ctr" | "b";
  insets: [number, number, number, number];
  wrap: boolean;
  vertical: boolean;
};
export type Box = { x: number; y: number; w: number; h: number; rot: number; flipH: boolean; flipV: boolean };
export type Line = { color: string; width: number; dash: boolean } | null;
export type ShapeEl = {
  kind: "shape";
  box: Box;
  geom: string;
  adj: number | null;
  fill: string | null;
  line: Line;
  text: TextBody | null;
  shadow: boolean;
};
export type PictureEl = {
  kind: "picture";
  box: Box;
  src: string | null;
  crop: [number, number, number, number];
  geom: string;
  line: Line;
};
export type TableCell = {
  text: TextBody;
  fill: string | null;
  span: number;
  rowSpan: number;
  hidden: boolean;
  borders: { l: Line; r: Line; t: Line; b: Line };
};
export type TableEl = { kind: "table"; box: Box; cols: number[]; rows: { h: number; cells: TableCell[] }[] };
export type ChartSeries = { name: string; color: string; values: number[]; pointColors?: string[] };
export type Chart = {
  type: "bar" | "column" | "line" | "area" | "pie" | "doughnut";
  stacked: boolean;
  title: string;
  categories: string[];
  series: ChartSeries[];
  legend: boolean;
  labels: boolean;
  textColor: string;
};
export type ChartEl = { kind: "chart"; box: Box; chart: Chart | null };
export type SlideEl = ShapeEl | PictureEl | TableEl | ChartEl;
export type Slide = {
  n: number;
  hidden: boolean;
  background: string;
  backgroundImage: string | null;
  elements: SlideEl[];
  notes: string;
  title: string;
};
export type Deck = { width: number; height: number; slides: Slide[]; urls: string[] };

const A = "http://schemas.openxmlformats.org/drawingml/2006/main";
const P = "http://schemas.openxmlformats.org/presentationml/2006/main";
const R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const C = "http://schemas.openxmlformats.org/drawingml/2006/chart";
const PKG = "http://schemas.openxmlformats.org/package/2006/relationships";

const IMAGE_TYPES: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  bmp: "image/bmp",
  svg: "image/svg+xml",
  tif: "image/tiff",
  tiff: "image/tiff",
};

/* ---------- XML helpers (namespace-aware, so prefixes in the file don't matter) ---------- */

const kids = (el: Element | null | undefined, ns: string, name: string): Element[] =>
  el ? Array.from(el.children).filter((c) => c.namespaceURI === ns && c.localName === name) : [];
const kid = (el: Element | null | undefined, ns: string, name: string): Element | null =>
  kids(el, ns, name)[0] ?? null;
/** The first descendant `name` reached through each step in turn. */
function path(el: Element | null | undefined, ...steps: [string, string][]): Element | null {
  let cur: Element | null | undefined = el;
  for (const [ns, name] of steps) {
    cur = kid(cur, ns, name);
    if (!cur) return null;
  }
  return cur ?? null;
}
const all = (el: Element | Document | null | undefined, ns: string, name: string): Element[] =>
  el ? Array.from(el.getElementsByTagNameNS(ns, name)) : [];
const num = (v: string | null | undefined, fallback = 0) => {
  const n = Number(v);
  return v != null && v !== "" && Number.isFinite(n) ? n : fallback;
};
const attr = (el: Element | null | undefined, name: string) => el?.getAttribute(name) ?? null;
const rid = (el: Element | null | undefined, name: string) => el?.getAttributeNS(R, name) ?? null;

/** A font name fit for CSS: letters, digits, spaces and dashes only. */
const safeFont = (name: string | null) => (name ?? "").replace(/[^\w\s-]/g, "").trim();

/* ---------- Colours ---------- */

type Rgb = [number, number, number];
type Theme = {
  colors: Record<string, string>;
  major: string;
  minor: string;
  fills: Element[];
  lines: Element[];
};

const hexOk = (v: string | null) => (v && /^[0-9a-f]{6}$/i.test(v) ? v.toUpperCase() : null);
const toRgb = (hex: string): Rgb => [
  Number.parseInt(hex.slice(0, 2), 16),
  Number.parseInt(hex.slice(2, 4), 16),
  Number.parseInt(hex.slice(4, 6), 16),
];

function rgbToHsl([r, g, b]: Rgb): Rgb {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h =
    max === rn ? (gn - bn) / d + (gn < bn ? 6 : 0) : max === gn ? (bn - rn) / d + 2 : (rn - gn) / d + 4;
  return [h / 6, s, l];
}
function hslToRgb([h, s, l]: Rgb): Rgb {
  if (s === 0) return [l * 255, l * 255, l * 255];
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s;
  const p = 2 * l - q;
  const f = (t: number) => {
    const u = t < 0 ? t + 1 : t > 1 ? t - 1 : t;
    if (u < 1 / 6) return p + (q - p) * 6 * u;
    if (u < 1 / 2) return q;
    if (u < 2 / 3) return p + (q - p) * (2 / 3 - u) * 6;
    return p;
  };
  return [f(h + 1 / 3) * 255, f(h) * 255, f(h - 1 / 3) * 255];
}

const SYSTEM: Record<string, string> = { windowText: "000000", window: "FFFFFF" };
const PRESET: Record<string, string> = {
  black: "000000",
  white: "FFFFFF",
  red: "FF0000",
  green: "008000",
  blue: "0000FF",
  yellow: "FFFF00",
  gray: "808080",
  grey: "808080",
  orange: "FFA500",
  purple: "800080",
};

/** The context a colour reference resolves in: the theme, and the master's map from tx1/bg1 to theme slots. */
type Ctx = { theme: Theme; map: Record<string, string>; placeholderColor?: string };

/** The CSS colour of a colour element (srgbClr, schemeClr, …) with its modifiers applied, or null. */
function color(el: Element | null, ctx: Ctx): string | null {
  if (!el) return null;
  let hex: string | null = null;
  switch (el.localName) {
    case "srgbClr":
      hex = hexOk(attr(el, "val"));
      break;
    case "sysClr":
      hex = hexOk(attr(el, "lastClr")) ?? SYSTEM[attr(el, "val") ?? ""] ?? null;
      break;
    case "prstClr":
      hex = PRESET[attr(el, "val") ?? ""] ?? null;
      break;
    case "scrgbClr":
      hex = [attr(el, "r"), attr(el, "g"), attr(el, "b")]
        .map((v) =>
          Math.round((num(v) / 100000) * 255)
            .toString(16)
            .padStart(2, "0"),
        )
        .join("");
      break;
    case "schemeClr": {
      const val = attr(el, "val") ?? "";
      if (val === "phClr") {
        hex = ctx.placeholderColor ?? null;
        break;
      }
      const slot = ctx.map[val] ?? val;
      hex = ctx.theme.colors[slot] ?? null;
      break;
    }
    default:
      return null;
  }
  if (!hex) return null;
  let rgb = toRgb(hex);
  let alpha = 1;
  for (const m of Array.from(el.children)) {
    const v = num(attr(m, "val")) / 100000;
    switch (m.localName) {
      case "lumMod": {
        const hsl = rgbToHsl(rgb);
        rgb = hslToRgb([hsl[0], hsl[1], Math.min(1, hsl[2] * v)]);
        break;
      }
      case "lumOff": {
        const hsl = rgbToHsl(rgb);
        rgb = hslToRgb([hsl[0], hsl[1], Math.min(1, Math.max(0, hsl[2] + v))]);
        break;
      }
      case "tint":
        rgb = rgb.map((c) => c + (255 - c) * (1 - v)) as Rgb;
        break;
      case "shade":
        rgb = rgb.map((c) => c * v) as Rgb;
        break;
      case "alpha":
        alpha = v;
        break;
    }
  }
  const [r, g, b] = rgb.map((c) => Math.round(Math.min(255, Math.max(0, c))));
  return alpha < 1 ? `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})` : `rgb(${r}, ${g}, ${b})`;
}
/** "rgb(r, g, b)" as six hex digits. */
const hexOf = (css: string) =>
  css
    .match(/\d+/g)
    ?.slice(0, 3)
    .map((v) => Number(v).toString(16).padStart(2, "0"))
    .join("") ?? null;
const colorIn = (parent: Element | null, ctx: Ctx) =>
  parent ? color(Array.from(parent.children)[0] ?? null, ctx) : null;

/** A fill element (solidFill, gradFill, noFill) as CSS: a colour, a gradient, "none", or null when there is none. */
function fill(spPr: Element | null, ctx: Ctx): string | null {
  if (!spPr) return null;
  for (const el of Array.from(spPr.children)) {
    if (el.namespaceURI !== A) continue;
    if (el.localName === "noFill") return "none";
    if (el.localName === "solidFill") return colorIn(el, ctx);
    if (el.localName === "gradFill") {
      const stops = all(el, A, "gs")
        .map((gs) => ({ pos: num(attr(gs, "pos")) / 1000, c: colorIn(gs, ctx) }))
        .filter((s): s is { pos: number; c: string } => s.c !== null)
        .sort((a, b) => a.pos - b.pos);
      if (stops.length === 0) return null;
      if (stops.length === 1) return stops[0].c;
      const lin = kid(el, A, "lin");
      const angle = lin ? num(attr(lin, "ang")) / 60000 + 90 : 180;
      const list = stops.map((s) => `${s.c} ${s.pos.toFixed(1)}%`).join(", ");
      return kid(el, A, "path")
        ? `radial-gradient(circle, ${list})`
        : `linear-gradient(${angle.toFixed(1)}deg, ${list})`;
    }
    if (el.localName === "pattFill") return colorIn(kid(el, A, "fgClr"), ctx);
  }
  return null;
}

function line(ln: Element | null, ctx: Ctx): Line | undefined {
  if (!ln) return undefined;
  if (kid(ln, A, "noFill")) return null;
  const c = colorIn(kid(ln, A, "solidFill"), ctx);
  if (!c) return undefined;
  const dash = attr(kid(ln, A, "prstDash"), "val");
  return {
    color: c,
    width: Math.max(0.75, num(attr(ln, "w"), 12700) / EMU_PER_PX),
    dash: !!dash && dash !== "solid",
  };
}

/* ---------- Package ---------- */

type Pkg = {
  zip: Record<string, Uint8Array>;
  xml: (name: string) => Document | null;
  rels: (name: string) => Map<string, { target: string; type: string }>;
  media: (name: string) => string | null;
  urls: string[];
};

const dirOf = (name: string) => name.slice(0, name.lastIndexOf("/") + 1);
function resolve(base: string, target: string): string {
  if (target.startsWith("/")) return target.slice(1);
  const parts = (dirOf(base) + target).split("/");
  const out: string[] = [];
  for (const p of parts) {
    if (p === "..") out.pop();
    else if (p !== ".") out.push(p);
  }
  return out.join("/");
}

function openPackage(data: ArrayBuffer): Pkg {
  const zip = unzipSync(new Uint8Array(data));
  const docs = new Map<string, Document | null>();
  const urls: string[] = [];
  const mediaUrls = new Map<string, string | null>();
  const xml = (name: string) => {
    if (!docs.has(name)) {
      const bytes = zip[name];
      if (!bytes) docs.set(name, null);
      else {
        const doc = new DOMParser().parseFromString(strFromU8(bytes), "application/xml");
        docs.set(name, doc.getElementsByTagName("parsererror").length ? null : doc);
      }
    }
    return docs.get(name) ?? null;
  };
  const rels = (name: string) => {
    const out = new Map<string, { target: string; type: string }>();
    const doc = xml(`${dirOf(name)}_rels/${name.slice(dirOf(name).length)}.rels`);
    for (const r of all(doc, PKG, "Relationship")) {
      const id = attr(r, "Id");
      const target = attr(r, "Target");
      if (!id || !target || attr(r, "TargetMode") === "External") continue;
      out.set(id, { target: resolve(name, target), type: attr(r, "Type") ?? "" });
    }
    return out;
  };
  const media = (name: string) => {
    if (!mediaUrls.has(name)) {
      const bytes = zip[name];
      const type = IMAGE_TYPES[name.split(".").pop()?.toLowerCase() ?? ""];
      if (!bytes || !type) mediaUrls.set(name, null);
      else {
        const url = URL.createObjectURL(new Blob([bytes as BlobPart], { type }));
        urls.push(url);
        mediaUrls.set(name, url);
      }
    }
    return mediaUrls.get(name) ?? null;
  };
  return { zip, xml, rels, media, urls };
}

function readTheme(doc: Document | null): Theme {
  const colors: Record<string, string> = {
    dk1: "000000",
    lt1: "FFFFFF",
    dk2: "44546A",
    lt2: "E7E6E6",
    accent1: "4472C4",
    accent2: "ED7D31",
    accent3: "A5A5A5",
    accent4: "FFC000",
    accent5: "5B9BD5",
    accent6: "70AD47",
    hlink: "0563C1",
    folHlink: "954F72",
  };
  const scheme = all(doc, A, "clrScheme")[0];
  for (const slot of Array.from(scheme?.children ?? [])) {
    const c = slot.children[0];
    if (!c) continue;
    const hex =
      c.localName === "srgbClr"
        ? hexOk(attr(c, "val"))
        : c.localName === "sysClr"
          ? (hexOk(attr(c, "lastClr")) ?? SYSTEM[attr(c, "val") ?? ""])
          : null;
    if (hex) colors[slot.localName] = hex;
  }
  const fonts = all(doc, A, "fontScheme")[0];
  const face = (which: string) =>
    safeFont(attr(path(fonts, [A, which], [A, "latin"]), "typeface")) || "Calibri";
  const fmt = all(doc, A, "fmtScheme")[0];
  return {
    colors,
    major: face("majorFont"),
    minor: face("minorFont"),
    fills: Array.from(kid(fmt, A, "fillStyleLst")?.children ?? []),
    lines: Array.from(kid(fmt, A, "lnStyleLst")?.children ?? []),
  };
}

/* ---------- Text styles ---------- */

/** One level's paragraph and run defaults (a lvlNpPr and its defRPr), as found along the inheritance chain. */
type Level = { pPr: Element | null; rPr: Element | null };

function levelsOf(lstStyle: Element | null): Level[] {
  const out: Level[] = [];
  for (let i = 1; i <= 9; i++) {
    const pPr = kid(lstStyle, A, `lvl${i}pPr`);
    out.push({ pPr, rPr: kid(pPr, A, "defRPr") });
  }
  return out;
}

/** The first value `pick` finds along the chain at this level. */
function inherit<T>(chain: Level[], pick: (l: Level) => T | null | undefined): T | null {
  for (const l of chain) {
    const v = pick(l);
    if (v !== null && v !== undefined) return v;
  }
  return null;
}

type Placeholder = { type: string; idx: string | null };
function placeholderOf(nvPr: Element | null): Placeholder | null {
  const ph = kid(nvPr, P, "ph");
  if (!ph) return null;
  return { type: attr(ph, "type") ?? "body", idx: attr(ph, "idx") };
}
const isTitle = (ph: Placeholder | null) => ph !== null && (ph.type === "title" || ph.type === "ctrTitle");

/** A layout's or master's shape that a slide placeholder inherits from: matched by idx, then by type. */
function findPlaceholder(tree: Element | null, ph: Placeholder): Element | null {
  if (!tree) return null;
  const shapes = all(tree, P, "sp");
  const info = shapes.map((sp) => ({ sp, ph: placeholderOf(path(sp, [P, "nvSpPr"], [P, "nvPr"])) }));
  return (
    (ph.idx !== null && info.find((i) => i.ph?.idx === ph.idx)?.sp) ||
    info.find((i) => i.ph?.type === ph.type)?.sp ||
    (isTitle(ph) ? info.find((i) => isTitle(i.ph))?.sp : null) ||
    null
  );
}

type Layer = { doc: Document | null; tree: Element | null; part: string };
type Render = {
  pkg: Pkg;
  theme: Theme;
  ctx: Ctx;
  slide: Layer;
  layout: Layer;
  master: Layer;
  masterStyles: { title: Level[]; body: Level[]; other: Level[] };
  defaults: Level[];
};

function readBox(xfrm: Element | null): Box | null {
  const off = kid(xfrm, A, "off");
  const ext = kid(xfrm, A, "ext");
  if (!off || !ext) return null;
  return {
    x: num(attr(off, "x")),
    y: num(attr(off, "y")),
    w: num(attr(ext, "cx")),
    h: num(attr(ext, "cy")),
    rot: num(attr(xfrm, "rot")) / 60000,
    flipH: attr(xfrm, "flipH") === "1",
    flipV: attr(xfrm, "flipV") === "1",
  };
}

/** A group's children are placed in its own coordinates; this maps them onto the slide. */
type Transform = (b: Box) => Box;
const identity: Transform = (b) => b;

function readText(
  txBody: Element | null,
  chain: Level[][],
  r: Render,
  fontColor: string | null,
  inheritedAnchor: string | null = null,
): TextBody | null {
  if (!txBody) return null;
  const bodyPr = kid(txBody, A, "bodyPr");
  const own = levelsOf(kid(txBody, A, "lstStyle"));
  const norm = kid(bodyPr, A, "normAutofit");
  const scale = norm ? num(attr(norm, "fontScale"), 100000) / 100000 : 1;
  const lineCut = norm ? num(attr(norm, "lnSpcReduction"), 0) / 100000 : 0;
  const paras: Para[] = [];
  for (const p of kids(txBody, A, "p")) {
    const pPr = kid(p, A, "pPr");
    const lvl = Math.min(8, num(attr(pPr, "lvl")));
    const levels: Level[] = [{ pPr, rPr: null }, own[lvl], ...chain.map((c) => c[lvl])];
    const pick = <T>(f: (l: Level) => T | null | undefined) => inherit(levels, f);
    const runFrom = (rPr: Element | null) => {
      const runLevels: Level[] = [{ pPr: null, rPr }, ...levels];
      const rp = <T>(f: (e: Element) => T | null | undefined) =>
        inherit(runLevels, (l) => (l.rPr ? f(l.rPr) : null));
      const size = (rp((e) => (attr(e, "sz") ? num(attr(e, "sz")) / 100 : null)) ?? 18) * scale;
      const typeface = rp((e) => attr(kid(e, A, "latin"), "typeface")) ?? "+mn-lt";
      const font =
        typeface === "+mj-lt" ? r.theme.major : typeface === "+mn-lt" ? r.theme.minor : safeFont(typeface);
      const fill = rp((e) => {
        const solid = kid(e, A, "solidFill");
        if (solid) return colorIn(solid, r.ctx);
        const grad = kid(e, A, "gradFill");
        return grad ? colorIn(kid(kid(grad, A, "gsLst"), A, "gs"), r.ctx) : null;
      });
      const flag = (name: string) =>
        rp((e) => (attr(e, name) === null ? null : attr(e, name) === "1")) ?? false;
      return {
        size,
        bold: flag("b"),
        italic: flag("i"),
        underline: (rp((e) => attr(e, "u")) ?? "none") !== "none",
        strike: (rp((e) => attr(e, "strike")) ?? "noStrike") !== "noStrike",
        color: fill ?? fontColor ?? `#${r.theme.colors[r.ctx.map.tx1 ?? "dk1"] ?? "000000"}`,
        font: font || r.theme.minor,
        baseline: num(rp((e) => attr(e, "baseline"))) / 1000,
      };
    };
    const runs: Run[] = [];
    for (const el of Array.from(p.children)) {
      if (el.localName === "r" || el.localName === "fld") {
        const text = kid(el, A, "t")?.textContent ?? "";
        if (text) runs.push({ text, ...runFrom(kid(el, A, "rPr")) });
      } else if (el.localName === "br") {
        runs.push({ text: "\n", br: true, ...runFrom(kid(el, A, "rPr")) });
      }
    }
    const end = runFrom(kid(p, A, "endParaRPr"));
    const algn = pick((l) => attr(l.pPr, "algn")) ?? "l";
    const spacing = (name: string): { pct: number } | { pts: number } | null => {
      const sp = pick((l) => kid(l.pPr, A, name));
      if (!sp) return null;
      const pct = kid(sp, A, "spcPct");
      const pts = kid(sp, A, "spcPts");
      if (pct) return { pct: num(attr(pct, "val")) / 100000 };
      if (pts) return { pts: num(attr(pts, "val")) / 100 };
      return null;
    };
    const lnSpc = spacing("lnSpc");
    const gap = (name: string) => {
      const s = spacing(name);
      if (!s) return 0;
      return "pts" in s ? s.pts : s.pct * (runs[0]?.size ?? end.size);
    };
    const hasText = runs.some((x) => !x.br && x.text.trim());
    let bullet: Para["bullet"] = null;
    if (hasText && !pick((l) => kid(l.pPr, A, "buNone"))) {
      const ch = pick((l) => attr(kid(l.pPr, A, "buChar"), "char"));
      const auto = pick((l) => attr(kid(l.pPr, A, "buAutoNum"), "type"));
      if (ch || auto) {
        const first = runs.find((x) => !x.br) ?? end;
        const pct = pick((l) => attr(kid(l.pPr, A, "buSzPct"), "val"));
        const bc = pick((l) => colorIn(kid(l.pPr, A, "buClr"), r.ctx));
        const bf = pick((l) => attr(kid(l.pPr, A, "buFont"), "typeface"));
        const index =
          paras.filter((x) => x.bullet && x.marL === num(pick((l) => attr(l.pPr, "marL")))).length + 1;
        bullet = {
          char: ch ?? autoNumber(auto ?? "arabicPeriod", index),
          color: bc ?? first.color,
          size: first.size * (pct ? num(pct) / 100000 : 1),
          font: safeFont(bf) || first.font,
        };
      }
    }
    paras.push({
      runs,
      align: algn === "ctr" ? "center" : algn === "r" ? "right" : algn === "just" ? "justify" : "left",
      marL: num(pick((l) => attr(l.pPr, "marL"))),
      indent: num(pick((l) => attr(l.pPr, "indent"))),
      bullet,
      line: lnSpc && "pct" in lnSpc ? { pct: Math.max(0.5, lnSpc.pct - lineCut) } : lnSpc,
      before: gap("spcBef"),
      after: gap("spcAft"),
      endSize: end.size,
    });
  }
  const inset = (name: string, d: number) => num(attr(bodyPr, name), d) / EMU_PER_PX;
  const anchor = attr(bodyPr, "anchor") ?? inheritedAnchor;
  return {
    paras,
    anchor: anchor === "ctr" ? "ctr" : anchor === "b" ? "b" : "t",
    insets: [inset("lIns", 91440), inset("tIns", 45720), inset("rIns", 91440), inset("bIns", 45720)],
    wrap: attr(bodyPr, "wrap") !== "none",
    vertical: ["vert", "vert270", "eaVert"].includes(attr(bodyPr, "vert") ?? ""),
  };
}

function autoNumber(type: string, n: number): string {
  const roman = (v: number) => {
    const map: [number, string][] = [
      [10, "x"],
      [9, "ix"],
      [5, "v"],
      [4, "iv"],
      [1, "i"],
    ];
    let out = "";
    let rest = v;
    for (const [k, s] of map) {
      while (rest >= k) {
        out += s;
        rest -= k;
      }
    }
    return out;
  };
  const alpha = (v: number) => String.fromCharCode(96 + (((v - 1) % 26) + 1));
  const body = type.startsWith("roman") ? roman(n) : type.startsWith("alpha") ? alpha(n) : String(n);
  const cased = /UC/.test(type) ? body.toUpperCase() : body;
  if (type.endsWith("ParenR")) return `${cased})`;
  if (type.endsWith("ParenBoth")) return `(${cased})`;
  return `${cased}.`;
}

/* ---------- Shapes ---------- */

function styleFill(style: Element | null, r: Render): string | null {
  const ref = kid(style, A, "fillRef");
  const idx = num(attr(ref, "idx"));
  if (!ref || idx === 0) return null;
  const c = colorIn(ref, r.ctx);
  const tpl = r.theme.fills[idx - 1];
  if (tpl && c) {
    // the theme's fill styles are drawn in the colour the shape's style names (phClr)
    const ctx = { ...r.ctx, placeholderColor: hexOf(c) ?? undefined };
    const wrapper = tpl.ownerDocument.createElementNS(A, "spPr");
    wrapper.appendChild(tpl.cloneNode(true));
    return fill(wrapper, ctx) ?? c;
  }
  return c;
}
function styleLine(style: Element | null, r: Render): Line | undefined {
  const ref = kid(style, A, "lnRef");
  if (!ref || num(attr(ref, "idx")) === 0) return undefined;
  const c = colorIn(ref, r.ctx);
  const tpl = r.theme.lines[num(attr(ref, "idx")) - 1];
  return c
    ? { color: c, width: Math.max(0.75, num(attr(tpl, "w"), 9525) / EMU_PER_PX), dash: false }
    : undefined;
}

function textChain(
  ph: Placeholder | null,
  layoutSp: Element | null,
  masterSp: Element | null,
  r: Render,
): Level[][] {
  const fromShape = (sp: Element | null) => levelsOf(path(sp, [P, "txBody"], [A, "lstStyle"]));
  const base = isTitle(ph) ? r.masterStyles.title : ph ? r.masterStyles.body : r.masterStyles.other;
  return [fromShape(layoutSp), fromShape(masterSp), base, r.defaults];
}

function elementsOf(
  tree: Element | null,
  r: Render,
  layer: "slide" | "layout" | "master",
  t: Transform,
): SlideEl[] {
  const out: SlideEl[] = [];
  for (const el of Array.from(tree?.children ?? [])) {
    if (el.namespaceURI !== P) continue;
    if (el.localName === "sp" || el.localName === "cxnSp") {
      const nv = kid(el, P, el.localName === "sp" ? "nvSpPr" : "nvCxnSpPr");
      const ph = placeholderOf(kid(nv, P, "nvPr"));
      // a layout's or master's placeholders are prompts for the slide, never drawn on it
      if (ph && layer !== "slide") continue;
      const layoutSp = ph ? findPlaceholder(r.layout.tree, ph) : null;
      const masterSp = ph ? findPlaceholder(r.master.tree, ph) : null;
      const spPr = kid(el, P, "spPr");
      const box =
        readBox(kid(spPr, A, "xfrm")) ??
        readBox(path(layoutSp, [P, "spPr"], [A, "xfrm"])) ??
        readBox(path(masterSp, [P, "spPr"], [A, "xfrm"]));
      if (!box) continue;
      const style = kid(el, P, "style");
      const geomEl = kid(spPr, A, "prstGeom");
      const geom = attr(geomEl, "prst") ?? (kid(spPr, A, "custGeom") ? "rect" : "rect");
      const gd = all(geomEl, A, "gd")[0];
      const fontRef = kid(style, A, "fontRef");
      const fillCss =
        fill(spPr, r.ctx) ??
        fill(path(layoutSp, [P, "spPr"]), r.ctx) ??
        fill(path(masterSp, [P, "spPr"]), r.ctx) ??
        styleFill(style, r);
      const ln = line(kid(spPr, A, "ln"), r.ctx);
      const chain = textChain(ph, layoutSp, masterSp, r);
      // a placeholder keeps its layout's or master's vertical alignment unless it sets its own
      const anchor =
        attr(path(layoutSp, [P, "txBody"], [A, "bodyPr"]), "anchor") ??
        attr(path(masterSp, [P, "txBody"], [A, "bodyPr"]), "anchor");
      const text = readText(kid(el, P, "txBody"), chain, r, colorIn(fontRef, r.ctx), anchor);
      out.push({
        kind: "shape",
        box: t(box),
        geom: el.localName === "cxnSp" ? "line" : geom,
        adj: gd ? num((attr(gd, "fmla") ?? "").replace(/^val\s*/, ""), Number.NaN) : null,
        fill: fillCss === "none" ? null : fillCss,
        line: ln === undefined ? (styleLine(style, r) ?? null) : ln,
        text,
        shadow: !!path(spPr, [A, "effectLst"], [A, "outerShdw"]),
      });
    } else if (el.localName === "pic") {
      const spPr = kid(el, P, "spPr");
      const box = readBox(kid(spPr, A, "xfrm"));
      if (!box) continue;
      const blipFill = kid(el, P, "blipFill");
      const blip = kid(blipFill, A, "blip");
      const rel = r.pkg.rels(r[layer].part).get(rid(blip, "embed") ?? "");
      const src = kid(blipFill, A, "srcRect");
      const ln = line(kid(spPr, A, "ln"), r.ctx);
      out.push({
        kind: "picture",
        box: t(box),
        src: rel ? r.pkg.media(rel.target) : null,
        crop: [num(attr(src, "l")), num(attr(src, "t")), num(attr(src, "r")), num(attr(src, "b"))].map(
          (v) => v / 100000,
        ) as [number, number, number, number],
        geom: attr(kid(spPr, A, "prstGeom"), "prst") ?? "rect",
        line: ln ?? null,
      });
    } else if (el.localName === "grpSp") {
      const xfrm = path(el, [P, "grpSpPr"], [A, "xfrm"]);
      const own = readBox(xfrm);
      const chOff = kid(xfrm, A, "chOff");
      const chExt = kid(xfrm, A, "chExt");
      let inner = t;
      if (own && chOff && chExt) {
        const sx = own.w / Math.max(1, num(attr(chExt, "cx"), own.w));
        const sy = own.h / Math.max(1, num(attr(chExt, "cy"), own.h));
        const ox = num(attr(chOff, "x"));
        const oy = num(attr(chOff, "y"));
        inner = (b) =>
          t({ ...b, x: own.x + (b.x - ox) * sx, y: own.y + (b.y - oy) * sy, w: b.w * sx, h: b.h * sy });
      }
      out.push(...elementsOf(el, r, layer, inner));
    } else if (el.localName === "graphicFrame") {
      const box = readBox(kid(el, P, "xfrm"));
      if (!box) continue;
      const data = path(el, [A, "graphic"], [A, "graphicData"]);
      const tbl = kid(data, A, "tbl");
      if (tbl) out.push(readTable(tbl, t(box), r));
      const chartRef = kid(data, C, "chart");
      if (chartRef) {
        const rel = r.pkg.rels(r[layer].part).get(rid(chartRef, "id") ?? "");
        out.push({ kind: "chart", box: t(box), chart: rel ? readChart(r.pkg.xml(rel.target), r) : null });
      }
    }
  }
  // mc:AlternateContent sits in another namespace; its fallback holds ordinary shapes
  for (const alt of Array.from(tree?.children ?? []).filter((c) => c.localName === "AlternateContent")) {
    const fallback = Array.from(alt.children).find((c) => c.localName === "Fallback");
    if (fallback) out.push(...elementsOf(fallback, r, layer, t));
  }
  return out;
}

function readTable(tbl: Element, box: Box, r: Render): TableEl {
  const cols = kids(kid(tbl, A, "tblGrid"), A, "gridCol").map((c) => num(attr(c, "w")) / EMU_PER_PX);
  const styled = attr(kid(tbl, A, "tblPr"), "firstRow") === "1";
  const banded = attr(kid(tbl, A, "tblPr"), "bandRow") === "1";
  const accent = `#${r.theme.colors.accent1}`;
  const rows = kids(tbl, A, "tr").map((tr, ri) => ({
    h: num(attr(tr, "h")) / EMU_PER_PX,
    cells: kids(tr, A, "tc").map((tc) => {
      const tcPr = kid(tc, A, "tcPr");
      const border = (name: string) => line(kid(tcPr, A, name), r.ctx) ?? null;
      const own = fill(tcPr, r.ctx);
      const header = styled && ri === 0;
      const textColor = header && !own ? "#FFFFFF" : null;
      const text = readText(kid(tc, A, "txBody"), [r.masterStyles.other, r.defaults], r, textColor) ?? {
        paras: [],
        anchor: "t" as const,
        insets: [0, 0, 0, 0] as [number, number, number, number],
        wrap: true,
        vertical: false,
      };
      const anchor = attr(tcPr, "anchor");
      text.anchor = anchor === "ctr" ? "ctr" : anchor === "b" ? "b" : "t";
      text.insets = [
        num(attr(tcPr, "marL"), 91440) / EMU_PER_PX,
        num(attr(tcPr, "marT"), 45720) / EMU_PER_PX,
        num(attr(tcPr, "marR"), 91440) / EMU_PER_PX,
        num(attr(tcPr, "marB"), 45720) / EMU_PER_PX,
      ];
      return {
        text,
        fill:
          own === "none"
            ? null
            : (own ?? (header ? accent : banded && ri % 2 === 1 ? "rgba(0, 0, 0, 0.04)" : null)),
        span: num(attr(tc, "gridSpan"), 1),
        rowSpan: num(attr(tc, "rowSpan"), 1),
        hidden: attr(tc, "hMerge") === "1" || attr(tc, "vMerge") === "1",
        borders: { l: border("lnL"), r: border("lnR"), t: border("lnT"), b: border("lnB") },
      };
    }),
  }));
  return { kind: "table", box, cols, rows };
}

function readChart(doc: Document | null, r: Render): Chart | null {
  if (!doc) return null;
  const plot = all(doc, C, "plotArea")[0];
  if (!plot) return null;
  const kinds: [string, Chart["type"]][] = [
    ["barChart", "column"],
    ["bar3DChart", "column"],
    ["lineChart", "line"],
    ["line3DChart", "line"],
    ["areaChart", "area"],
    ["pieChart", "pie"],
    ["pie3DChart", "pie"],
    ["doughnutChart", "doughnut"],
  ];
  const found = kinds.map(([name, type]) => ({ el: kid(plot, C, name), type })).find((k) => k.el);
  if (!found?.el) return null;
  const group = found.el;
  let type = found.type;
  if (type === "column" && attr(kid(group, C, "barDir"), "val") === "bar") type = "bar";
  const grouping = attr(kid(group, C, "grouping"), "val") ?? "clustered";
  const strings = (el: Element | null) => {
    const cache = all(el, C, "strCache")[0] ?? all(el, C, "numCache")[0];
    const pts = all(cache, C, "pt");
    const out: string[] = [];
    for (const pt of pts) out[num(attr(pt, "idx"))] = kid(pt, C, "v")?.textContent ?? "";
    return out;
  };
  const palette = ["accent1", "accent2", "accent3", "accent4", "accent5", "accent6"].map(
    (s) => `#${r.theme.colors[s]}`,
  );
  const series = kids(group, C, "ser").map((ser, i) => {
    const values = strings(kid(ser, C, "val")).map((v) => num(v));
    const spPr = kid(ser, C, "spPr");
    const own = fill(spPr, r.ctx) ?? line(kid(spPr, A, "ln"), r.ctx)?.color ?? null;
    return {
      name: strings(kid(ser, C, "tx")).join(" ") || `Series ${i + 1}`,
      color: own && own !== "none" ? own : palette[i % palette.length],
      values,
      points: kids(ser, C, "dPt").map((d) => ({
        idx: num(attr(kid(d, C, "idx"), "val")),
        color: fill(kid(d, C, "spPr"), r.ctx),
      })),
      cats: strings(kid(ser, C, "cat")),
    };
  });
  if (series.length === 0) return null;
  // pie slices take their colours from the data points, else from the palette
  const pie = type === "pie" || type === "doughnut";
  const categories = series[0].cats.length ? series[0].cats : series[0].values.map((_, i) => String(i + 1));
  const title = all(all(doc, C, "title")[0], A, "t")
    .map((t) => t.textContent ?? "")
    .join("");
  const txColor = colorIn(all(all(doc, C, "txPr")[0], A, "solidFill")[0] ?? null, r.ctx);
  return {
    type,
    stacked: grouping === "stacked" || grouping === "percentStacked",
    title,
    categories,
    series: series.map((s) => ({
      name: s.name,
      color: s.color,
      values: s.values,
      ...(pie && {
        pointColors: categories.map(
          (_, i) => s.points.find((p) => p.idx === i)?.color ?? palette[i % palette.length],
        ),
      }),
    })),
    legend: !!all(doc, C, "legend")[0],
    labels: attr(all(group, C, "showVal")[0], "val") === "1",
    textColor: txColor ?? "#595959",
  };
}

/* ---------- Background ---------- */

function background(r: Render): { color: string; image: string | null } {
  for (const layer of [r.slide, r.layout, r.master]) {
    const bg = path(layer.doc?.documentElement, [P, "cSld"], [P, "bg"]);
    if (!bg) continue;
    const bgPr = kid(bg, P, "bgPr");
    if (bgPr) {
      const blip = all(bgPr, A, "blip")[0];
      if (blip) {
        const rel = r.pkg.rels(layer.part).get(rid(blip, "embed") ?? "");
        const url = rel ? r.pkg.media(rel.target) : null;
        if (url) return { color: "#FFFFFF", image: url };
      }
      const f = fill(bgPr, r.ctx);
      if (f && f !== "none") return { color: f, image: null };
    }
    const ref = kid(bg, P, "bgRef");
    if (ref) {
      const c = colorIn(ref, r.ctx);
      if (c) return { color: c, image: null };
    }
  }
  return { color: `#${r.theme.colors[r.ctx.map.bg1 ?? "lt1"] ?? "FFFFFF"}`, image: null };
}

/* ---------- Deck ---------- */

export function readDeck(data: ArrayBuffer): Deck {
  const pkg = openPackage(data);
  const presName = "ppt/presentation.xml";
  const pres = pkg.xml(presName);
  if (!pres) throw new Error("not a presentation");
  const size = all(pres, P, "sldSz")[0];
  const width = num(attr(size, "cx"), 12192000) / EMU_PER_PX;
  const height = num(attr(size, "cy"), 6858000) / EMU_PER_PX;
  const presRels = pkg.rels(presName);
  let order = all(pres, P, "sldId")
    .map((s) => presRels.get(rid(s, "id") ?? "")?.target)
    .filter((t): t is string => !!t && !!pkg.zip[t]);
  if (order.length === 0) {
    order = Object.keys(pkg.zip)
      .filter((n) => /^ppt\/slides\/slide\d+\.xml$/.test(n))
      .sort((a, b) => num(a.match(/\d+/)?.[0]) - num(b.match(/\d+/)?.[0]));
  }
  const defaults = levelsOf(all(pres, P, "defaultTextStyle")[0] ?? null);

  const slides = order.map((part, i): Slide => {
    const doc = pkg.xml(part);
    const rels = pkg.rels(part);
    const layoutPart = [...rels.values()].find((x) => x.type.endsWith("/slideLayout"))?.target ?? "";
    const layoutDoc = pkg.xml(layoutPart);
    const masterPart =
      [...pkg.rels(layoutPart).values()].find((x) => x.type.endsWith("/slideMaster"))?.target ?? "";
    const masterDoc = pkg.xml(masterPart);
    const themePart = [...pkg.rels(masterPart).values()].find((x) => x.type.endsWith("/theme"))?.target ?? "";
    const theme = readTheme(pkg.xml(themePart));
    const clrMap = all(masterDoc, P, "clrMap")[0];
    const override = all(doc, A, "overrideClrMapping")[0];
    const map: Record<string, string> = { tx1: "dk1", tx2: "dk2", bg1: "lt1", bg2: "lt2" };
    for (const source of [clrMap, override]) {
      for (const a of Array.from(source?.attributes ?? [])) map[a.name] = a.value;
    }
    const txStyles = all(masterDoc, P, "txStyles")[0];
    const tree = (d: Document | null) => path(d?.documentElement, [P, "cSld"], [P, "spTree"]);
    const r: Render = {
      pkg,
      theme,
      ctx: { theme, map },
      slide: { doc, tree: tree(doc), part },
      layout: { doc: layoutDoc, tree: tree(layoutDoc), part: layoutPart },
      master: { doc: masterDoc, tree: tree(masterDoc), part: masterPart },
      masterStyles: {
        title: levelsOf(kid(txStyles, P, "titleStyle")),
        body: levelsOf(kid(txStyles, P, "bodyStyle")),
        other: levelsOf(kid(txStyles, P, "otherStyle")),
      },
      defaults,
    };
    const showMaster = attr(layoutDoc?.documentElement, "showMasterSp") !== "0";
    const showLayout = attr(doc?.documentElement, "showMasterSp") !== "0";
    const elements = [
      ...(showLayout && showMaster ? elementsOf(r.master.tree, r, "master", identity) : []),
      ...(showLayout ? elementsOf(r.layout.tree, r, "layout", identity) : []),
      ...elementsOf(r.slide.tree, r, "slide", identity),
    ];
    const bg = background(r);
    const notesPart = [...rels.values()].find((x) => x.type.endsWith("/notesSlide"))?.target;
    const notesDoc = notesPart ? pkg.xml(notesPart) : null;
    const notes = all(notesDoc, P, "sp")
      .filter((sp) => placeholderOf(path(sp, [P, "nvSpPr"], [P, "nvPr"]))?.type === "body")
      .flatMap((sp) =>
        all(sp, A, "p").map((p) =>
          all(p, A, "t")
            .map((t) => t.textContent ?? "")
            .join(""),
        ),
      )
      .join("\n")
      .trim();
    const titleSp = all(r.slide.tree, P, "sp").find((sp) =>
      isTitle(placeholderOf(path(sp, [P, "nvSpPr"], [P, "nvPr"]))),
    );
    const firstText = all(r.slide.tree, A, "t")[0]?.textContent ?? "";
    return {
      n: i + 1,
      hidden: attr(doc?.documentElement, "show") === "0",
      background: bg.color,
      backgroundImage: bg.image,
      elements,
      notes,
      title: (titleSp
        ? all(titleSp, A, "t")
            .map((t) => t.textContent ?? "")
            .join("")
        : firstText
      ).trim(),
    };
  });
  return { width, height, slides, urls: pkg.urls };
}
