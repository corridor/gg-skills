/**
 * A PowerPoint viewer for the file canvas: the current slide drawn as it was laid out, thumbnails to pick one,
 * the arrow keys to page, speaker notes, and full screen to present. Slides come from `readDeck`; every bit of
 * text is drawn by React as text, never as HTML.
 */
import { type CSSProperties, type KeyboardEvent, memo, useEffect, useRef, useState } from "react";
import { Chevron } from "./PdfViewer";
import {
  type Box,
  type Chart,
  type Deck,
  EMU_PER_PX,
  type Line,
  type Para,
  type Run,
  readDeck,
  type Slide,
  type SlideEl,
  type TableEl,
  type TextBody,
} from "./pptx";

const px = (emu: number) => emu / EMU_PER_PX;
const FALLBACK_FONTS = `"Carlito", "Segoe UI", "Helvetica Neue", Arial, sans-serif`;
const family = (font: string) => (font ? `"${font}", ${FALLBACK_FONTS}` : FALLBACK_FONTS);

function useSize(el: React.RefObject<HTMLElement | null>) {
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const node = el.current;
    if (!node) return;
    const read = () => setSize({ w: node.clientWidth, h: node.clientHeight });
    read();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(read);
    ro.observe(node);
    return () => ro.disconnect();
  }, [el]);
  return size;
}

/* ---------- Text ---------- */

function lineHeight(p: Para): string | number {
  if (!p.line) return 1.2;
  return "pct" in p.line ? 1.2 * p.line.pct : `${p.line.pts}pt`;
}

function RunSpan({ run }: { run: Run }) {
  if (run.br) return <br />;
  const style: CSSProperties = {
    fontSize: `${run.size}pt`,
    fontWeight: run.bold ? 700 : undefined,
    fontStyle: run.italic ? "italic" : undefined,
    textDecoration:
      [run.underline && "underline", run.strike && "line-through"].filter(Boolean).join(" ") || undefined,
    color: run.color,
    fontFamily: family(run.font),
  };
  if (run.baseline) {
    style.verticalAlign = run.baseline > 0 ? "super" : "sub";
    style.fontSize = `${run.size * 0.65}pt`;
  }
  return <span style={style}>{run.text}</span>;
}

function Paragraphs({ paras }: { paras: Para[] }) {
  return (
    <>
      {paras.map((p, i) => {
        const size = p.runs.find((r) => !r.br)?.size ?? p.endSize;
        const hang = p.bullet ? Math.max(px(-p.indent), size * 1.1) : 0;
        return (
          <p
            // biome-ignore lint/suspicious/noArrayIndexKey: paragraphs have no identity but their place
            key={i}
            className="slide-para"
            style={{
              textAlign: p.align,
              paddingLeft: px(p.marL) + (p.bullet && p.indent >= 0 ? hang : 0),
              textIndent: p.bullet ? -hang : px(p.indent),
              lineHeight: lineHeight(p),
              marginTop: i === 0 ? 0 : `${p.before}pt`,
              marginBottom: `${p.after}pt`,
              fontSize: `${size}pt`,
            }}
          >
            {p.bullet && (
              <span
                className="slide-bullet"
                style={{
                  width: hang,
                  color: p.bullet.color,
                  fontSize: `${p.bullet.size}pt`,
                  fontFamily: family(p.bullet.font),
                }}
              >
                {p.bullet.char}
              </span>
            )}
            {p.runs.length === 0 ? (
              <br />
            ) : (
              p.runs.map((r, j) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: runs have no identity but their place
                <RunSpan key={j} run={r} />
              ))
            )}
          </p>
        );
      })}
    </>
  );
}

function TextFrame({ body }: { body: TextBody }) {
  const [l, t, r, b] = body.insets;
  return (
    <div
      className="slide-text"
      style={{
        justifyContent: body.anchor === "ctr" ? "center" : body.anchor === "b" ? "flex-end" : "flex-start",
        padding: `${t}px ${r}px ${b}px ${l}px`,
        whiteSpace: body.wrap ? "pre-wrap" : "pre",
        writingMode: body.vertical ? "vertical-rl" : undefined,
      }}
    >
      <Paragraphs paras={body.paras} />
    </div>
  );
}

/* ---------- Shapes ---------- */

const POLYGONS: Record<string, string> = {
  triangle: "50% 0, 100% 100%, 0 100%",
  rtTriangle: "0 0, 100% 100%, 0 100%",
  diamond: "50% 0, 100% 50%, 50% 100%, 0 50%",
  parallelogram: "25% 0, 100% 0, 75% 100%, 0 100%",
  trapezoid: "25% 0, 75% 0, 100% 100%, 0 100%",
  pentagon: "50% 0, 100% 38%, 82% 100%, 18% 100%, 0 38%",
  hexagon: "25% 0, 75% 0, 100% 50%, 75% 100%, 25% 100%, 0 50%",
  octagon: "30% 0, 70% 0, 100% 30%, 100% 70%, 70% 100%, 30% 100%, 0 70%, 0 30%",
  homePlate: "0 0, 85% 0, 100% 50%, 85% 100%, 0 100%",
  chevron: "0 0, 80% 0, 100% 50%, 80% 100%, 0 100%, 20% 50%",
  rightArrow: "0 25%, 70% 25%, 70% 0, 100% 50%, 70% 100%, 70% 75%, 0 75%",
  leftArrow: "30% 0, 30% 25%, 100% 25%, 100% 75%, 30% 75%, 30% 100%, 0 50%",
  upArrow: "50% 0, 100% 30%, 75% 30%, 75% 100%, 25% 100%, 25% 30%, 0 30%",
  downArrow: "25% 0, 75% 0, 75% 70%, 100% 70%, 50% 100%, 0 70%, 25% 70%",
  plus: "35% 0, 65% 0, 65% 35%, 100% 35%, 100% 65%, 65% 65%, 65% 100%, 35% 100%, 35% 65%, 0 65%, 0 35%, 35% 35%",
  star5: "50% 0, 61% 35%, 98% 35%, 68% 57%, 79% 91%, 50% 70%, 21% 91%, 32% 57%, 2% 35%, 39% 35%",
};

function boxStyle(box: Box): CSSProperties {
  const transforms = [
    box.rot ? `rotate(${box.rot}deg)` : "",
    box.flipH ? "scaleX(-1)" : "",
    box.flipV ? "scaleY(-1)" : "",
  ].filter(Boolean);
  return {
    left: px(box.x),
    top: px(box.y),
    width: px(box.w),
    height: px(box.h),
    transform: transforms.length ? transforms.join(" ") : undefined,
  };
}

const border = (line: Line) =>
  line ? `${line.width}px ${line.dash ? "dashed" : "solid"} ${line.color}` : undefined;

function geometry(geom: string, adj: number | null, box: Box): CSSProperties {
  if (geom === "ellipse" || geom === "flowChartConnector") return { borderRadius: "50%" };
  if (geom === "roundRect" || geom === "flowChartAlternateProcess") {
    const a = adj !== null && Number.isFinite(adj) ? adj : 16667;
    return { borderRadius: (Math.min(px(box.w), px(box.h)) * a) / 100000 };
  }
  if (geom === "round2SameRect") {
    const r = Math.min(px(box.w), px(box.h)) * 0.16667;
    return { borderRadius: `${r}px ${r}px 0 0` };
  }
  const poly = POLYGONS[geom];
  return poly ? { clipPath: `polygon(${poly})` } : {};
}

function ElementView({ el }: { el: SlideEl }) {
  if (el.kind === "shape") {
    if (el.geom === "line" || el.geom === "straightConnector1" || el.geom.startsWith("bentConnector")) {
      const w = Math.max(1, px(el.box.w));
      const h = Math.max(1, px(el.box.h));
      const line = el.line ?? { color: "#000", width: 1, dash: false };
      return (
        <svg
          className="slide-el"
          style={{ ...boxStyle(el.box), overflow: "visible" }}
          viewBox={`0 0 ${w} ${h}`}
        >
          <title>Line</title>
          <line
            x1={0}
            y1={0}
            x2={px(el.box.w)}
            y2={px(el.box.h)}
            stroke={line.color}
            strokeWidth={line.width}
            strokeDasharray={line.dash ? `${line.width * 3} ${line.width * 2}` : undefined}
          />
        </svg>
      );
    }
    return (
      <div
        className="slide-el"
        style={{
          ...boxStyle(el.box),
          ...geometry(el.geom, el.adj, el.box),
          background: el.fill ?? undefined,
          border: border(el.line),
          boxShadow: el.shadow && el.fill ? "0 2px 6px rgb(0 0 0 / 18%)" : undefined,
        }}
      >
        {el.text && <TextFrame body={el.text} />}
      </div>
    );
  }
  if (el.kind === "picture") {
    const [l, t, r, b] = el.crop;
    const w = 1 - l - r;
    const h = 1 - t - b;
    return (
      <div
        className="slide-el slide-picture"
        style={{ ...boxStyle(el.box), ...geometry(el.geom, null, el.box), border: border(el.line) }}
      >
        {el.src ? (
          <img
            src={el.src}
            alt=""
            draggable={false}
            style={{
              left: `${(-l / w) * 100}%`,
              top: `${(-t / h) * 100}%`,
              width: `${100 / w}%`,
              height: `${100 / h}%`,
            }}
          />
        ) : (
          <span className="slide-missing">Picture</span>
        )}
      </div>
    );
  }
  if (el.kind === "table") return <TableView el={el} />;
  return (
    <div className="slide-el" style={boxStyle(el.box)}>
      {el.chart ? (
        <ChartView chart={el.chart} w={px(el.box.w)} h={px(el.box.h)} />
      ) : (
        <span className="slide-missing">Chart</span>
      )}
    </div>
  );
}

function TableView({ el }: { el: TableEl }) {
  const width = el.cols.reduce((a, b) => a + b, 0);
  return (
    <div className="slide-el" style={boxStyle(el.box)}>
      <table className="slide-table" style={{ width }}>
        <colgroup>
          {el.cols.map((w, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: columns have no identity but their place
            <col key={i} style={{ width: w }} />
          ))}
        </colgroup>
        <tbody>
          {el.rows.map((row, ri) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: rows have no identity but their place
            <tr key={ri} style={{ height: row.h }}>
              {row.cells.map((cell, ci) =>
                cell.hidden ? null : (
                  <td
                    // biome-ignore lint/suspicious/noArrayIndexKey: cells have no identity but their place
                    key={ci}
                    colSpan={cell.span}
                    rowSpan={cell.rowSpan}
                    style={{
                      background: cell.fill ?? undefined,
                      verticalAlign:
                        cell.text.anchor === "ctr" ? "middle" : cell.text.anchor === "b" ? "bottom" : "top",
                      padding: `${cell.text.insets[1]}px ${cell.text.insets[2]}px ${cell.text.insets[3]}px ${cell.text.insets[0]}px`,
                      borderLeft: border(cell.borders.l),
                      borderRight: border(cell.borders.r),
                      borderTop: border(cell.borders.t),
                      borderBottom: border(cell.borders.b),
                    }}
                  >
                    <Paragraphs paras={cell.text.paras} />
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- Charts ---------- */

function niceTicks(min: number, max: number, count = 5): number[] {
  if (max === min) return [min, min + 1];
  const span = max - min;
  const step0 = span / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) ?? mag * 10;
  const out: number[] = [];
  for (let v = Math.floor(min / step) * step; v <= max + step * 0.001; v += step)
    out.push(Number(v.toFixed(10)));
  if (out[out.length - 1] < max) out.push(out[out.length - 1] + step);
  return out;
}
const short = (v: number) =>
  Math.abs(v) >= 1e9
    ? `${+(v / 1e9).toFixed(1)}B`
    : Math.abs(v) >= 1e6
      ? `${+(v / 1e6).toFixed(1)}M`
      : Math.abs(v) >= 1e4
        ? `${+(v / 1e3).toFixed(1)}K`
        : `${+v.toFixed(2)}`;

function ChartView({ chart, w, h }: { chart: Chart; w: number; h: number }) {
  const font = Math.max(10, Math.min(14, h / 22));
  const top = chart.title ? font * 2.4 : font;
  const legendH = chart.legend ? font * 2 : 0;
  const pie = chart.type === "pie" || chart.type === "doughnut";
  const ink = chart.textColor;
  const legendItems = pie
    ? chart.categories.map((c, i) => ({
        name: c,
        color: chart.series[0].pointColors?.[i] ?? chart.series[0].color,
      }))
    : chart.series.map((s) => ({ name: s.name, color: s.color }));

  let plot: React.ReactNode;
  if (pie) {
    const s = chart.series[0];
    const total = s.values.reduce((a, b) => a + Math.max(0, b), 0) || 1;
    const cx = w / 2;
    const cy = top + (h - top - legendH) / 2;
    const radius = Math.max(4, Math.min(w, h - top - legendH) / 2 - font);
    const inner = chart.type === "doughnut" ? radius * 0.55 : 0;
    let angle = -Math.PI / 2;
    plot = s.values.map((v, i) => {
      const a0 = angle;
      const a1 = angle + (Math.max(0, v) / total) * Math.PI * 2;
      angle = a1;
      const large = a1 - a0 > Math.PI ? 1 : 0;
      const p = (a: number, r: number) => `${cx + Math.cos(a) * r} ${cy + Math.sin(a) * r}`;
      const d = inner
        ? `M ${p(a0, radius)} A ${radius} ${radius} 0 ${large} 1 ${p(a1, radius)} L ${p(a1, inner)} A ${inner} ${inner} 0 ${large} 0 ${p(a0, inner)} Z`
        : `M ${cx} ${cy} L ${p(a0, radius)} A ${radius} ${radius} 0 ${large} 1 ${p(a1, radius)} Z`;
      const mid = (a0 + a1) / 2;
      const lr = inner ? (radius + inner) / 2 : radius * 0.62;
      return (
        // biome-ignore lint/suspicious/noArrayIndexKey: slices have no identity but their place
        <g key={i}>
          <path d={d} fill={s.pointColors?.[i] ?? s.color} stroke="#fff" strokeWidth={1.5} />
          {chart.labels && v > 0 && (
            <text
              x={cx + Math.cos(mid) * lr}
              y={cy + Math.sin(mid) * lr}
              fontSize={font}
              fill="#fff"
              textAnchor="middle"
              dominantBaseline="middle"
            >
              {short(v)}
            </text>
          )}
        </g>
      );
    });
  } else {
    const horizontal = chart.type === "bar";
    const n = chart.categories.length;
    const totals = chart.categories.map((_, i) =>
      chart.series.reduce((a, s) => a + Math.max(0, s.values[i] ?? 0), 0),
    );
    const values = chart.series.flatMap((s) => s.values);
    const max = chart.stacked ? Math.max(0, ...totals) : Math.max(0, ...values);
    const min = Math.min(0, ...values);
    const ticks = niceTicks(min, max);
    const lo = ticks[0];
    const hi = ticks[ticks.length - 1];
    const labelW = horizontal
      ? Math.min(w * 0.3, Math.max(...chart.categories.map((c) => c.length)) * font * 0.55 + 8)
      : Math.max(...ticks.map((t) => short(t).length)) * font * 0.6 + 10;
    const x0 = labelW;
    const x1 = w - font;
    const y0 = top;
    const y1 = h - legendH - (horizontal ? font * 1.8 : font * 2);
    const val = (v: number) =>
      horizontal ? x0 + ((v - lo) / (hi - lo)) * (x1 - x0) : y1 - ((v - lo) / (hi - lo)) * (y1 - y0);
    const band = (horizontal ? y1 - y0 : x1 - x0) / Math.max(1, n);
    const groups = chart.stacked || chart.type !== "column" ? 1 : chart.series.length;
    const barSize = (band * 0.7) / (chart.type === "bar" && !chart.stacked ? chart.series.length : groups);
    const grid = ticks.map((t) => (
      <g key={t}>
        {horizontal ? (
          <line x1={val(t)} x2={val(t)} y1={y0} y2={y1} stroke="rgb(0 0 0 / 10%)" />
        ) : (
          <line x1={x0} x2={x1} y1={val(t)} y2={val(t)} stroke="rgb(0 0 0 / 10%)" />
        )}
        <text
          x={horizontal ? val(t) : x0 - 6}
          y={horizontal ? y1 + font * 1.3 : val(t)}
          fontSize={font}
          fill={ink}
          textAnchor={horizontal ? "middle" : "end"}
          dominantBaseline={horizontal ? "auto" : "middle"}
        >
          {short(t)}
        </text>
      </g>
    ));
    const cats = chart.categories.map((c, i) => (
      <text
        // biome-ignore lint/suspicious/noArrayIndexKey: categories have no identity but their place
        key={i}
        x={horizontal ? x0 - 6 : x0 + band * (i + 0.5)}
        y={horizontal ? y0 + band * (i + 0.5) : y1 + font * 1.3}
        fontSize={font}
        fill={ink}
        textAnchor={horizontal ? "end" : "middle"}
        dominantBaseline={horizontal ? "middle" : "auto"}
      >
        {c.length > 18 ? `${c.slice(0, 17)}…` : c}
      </text>
    ));
    let marks: React.ReactNode;
    if (chart.type === "line" || chart.type === "area") {
      marks = chart.series.map((s, si) => {
        const pts = s.values.map((v, i) => `${x0 + band * (i + 0.5)},${val(v)}`);
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: series have no identity but their place
          <g key={si}>
            {chart.type === "area" && (
              <polygon
                points={`${x0 + band * 0.5},${val(Math.max(lo, 0))} ${pts.join(" ")} ${x0 + band * (s.values.length - 0.5)},${val(Math.max(lo, 0))}`}
                fill={s.color}
                opacity={0.35}
              />
            )}
            <polyline points={pts.join(" ")} fill="none" stroke={s.color} strokeWidth={2.5} />
            {s.values.map((v, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: points have no identity but their place
              <circle key={i} cx={x0 + band * (i + 0.5)} cy={val(v)} r={3} fill={s.color} />
            ))}
          </g>
        );
      });
    } else {
      const stack = chart.categories.map(() => 0);
      marks = chart.series.map((s, si) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: series have no identity but their place
        <g key={si} fill={s.color}>
          {s.values.map((v, i) => {
            const from = chart.stacked ? stack[i] : 0;
            const to = from + v;
            if (chart.stacked) stack[i] = to;
            const offset = chart.stacked ? 0 : si;
            const start = band * i + band * 0.15 + barSize * offset;
            const a = val(from === 0 ? Math.max(lo, 0) : from);
            const b = val(to);
            const rect = horizontal
              ? { x: Math.min(a, b), y: y0 + start, width: Math.abs(b - a), height: barSize }
              : { x: x0 + start, y: Math.min(a, b), width: barSize, height: Math.abs(b - a) };
            return (
              // biome-ignore lint/suspicious/noArrayIndexKey: bars have no identity but their place
              <g key={i}>
                <rect {...rect} rx={Math.min(3, barSize / 4)} />
                {chart.labels && (
                  <text
                    x={horizontal ? rect.x + rect.width + 4 : rect.x + rect.width / 2}
                    y={horizontal ? rect.y + rect.height / 2 : rect.y - 4}
                    fontSize={font * 0.9}
                    fill={ink}
                    textAnchor={horizontal ? "start" : "middle"}
                    dominantBaseline={horizontal ? "middle" : "auto"}
                  >
                    {short(v)}
                  </text>
                )}
              </g>
            );
          })}
        </g>
      ));
    }
    plot = (
      <>
        {grid}
        {cats}
        {marks}
      </>
    );
  }

  let lx = 0;
  const legend = chart.legend
    ? legendItems.map((item, i) => {
        const x = lx;
        lx += item.name.length * font * 0.6 + font * 2.2;
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: legend items have no identity but their place
          <g key={i} transform={`translate(${x}, 0)`}>
            <rect width={font * 0.8} height={font * 0.8} y={-font * 0.4} rx={2} fill={item.color} />
            <text x={font * 1.2} fontSize={font} fill={ink} dominantBaseline="middle">
              {item.name}
            </text>
          </g>
        );
      })
    : null;

  return (
    <svg className="slide-chart" viewBox={`0 0 ${w} ${h}`} width={w} height={h} fontFamily={FALLBACK_FONTS}>
      <title>{chart.title || "Chart"}</title>
      {chart.title && (
        <text x={w / 2} y={font * 1.4} fontSize={font * 1.25} fontWeight={600} fill={ink} textAnchor="middle">
          {chart.title}
        </text>
      )}
      {plot}
      {legend && <g transform={`translate(${Math.max(0, (w - lx) / 2)}, ${h - font})`}>{legend}</g>}
    </svg>
  );
}

/* ---------- Slides ---------- */

/** One slide, drawn at the deck's size and scaled to `width` pixels wide. */
const SlideCanvas = memo(function SlideCanvas({
  deck,
  slide,
  width,
}: {
  deck: Deck;
  slide: Slide;
  width: number;
}) {
  const scale = width / deck.width;
  return (
    <div className="slide-frame" style={{ width, height: deck.height * scale }}>
      <div
        className="slide"
        style={{
          width: deck.width,
          height: deck.height,
          transform: `scale(${scale})`,
          background: slide.background,
          backgroundImage: slide.backgroundImage ? `url("${slide.backgroundImage}")` : undefined,
        }}
      >
        {slide.elements.map((el, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: shapes have no identity but their place
          <ElementView key={i} el={el} />
        ))}
      </div>
    </div>
  );
});

export function SlidesViewer({ data }: { data: ArrayBuffer }) {
  const [deck, setDeck] = useState<Deck | null>(null);
  const [error, setError] = useState(false);
  const [current, setCurrent] = useState(0);
  const [notes, setNotes] = useState(false);
  const [full, setFull] = useState(false);
  const viewer = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const rail = useRef<HTMLOListElement>(null);
  const stageSize = useSize(stage);
  const viewerSize = useSize(viewer);
  const narrow = viewerSize.w > 0 && viewerSize.w < 640;

  useEffect(() => {
    let made: Deck | null = null;
    try {
      made = readDeck(data);
      setDeck(made);
      setError(false);
    } catch {
      setError(true);
    }
    setCurrent(0);
    return () => {
      for (const url of made?.urls ?? []) URL.revokeObjectURL(url);
    };
  }, [data]);

  // Arrow keys work as soon as the deck opens.
  useEffect(() => {
    if (deck) viewer.current?.focus({ preventScroll: true });
  }, [deck]);

  useEffect(() => {
    const onChange = () => setFull(document.fullscreenElement === viewer.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  // The picked thumbnail scrolls into the rail's view, without moving the page around it.
  useEffect(() => {
    const list = rail.current;
    const item = list?.children[current] as HTMLElement | undefined;
    if (!list || !item) return;
    if (narrow) {
      const left = item.offsetLeft - (list.clientWidth - item.offsetWidth) / 2;
      list.scrollTo({ left, behavior: "smooth" });
    } else {
      const top = item.offsetTop - (list.clientHeight - item.offsetHeight) / 2;
      list.scrollTo({ top, behavior: "smooth" });
    }
  }, [current, narrow]);

  const count = deck?.slides.length ?? 0;
  const go = (n: number) => setCurrent(Math.min(count - 1, Math.max(0, n)));

  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (["ArrowRight", "ArrowDown", "PageDown", " "].includes(e.key)) {
      e.preventDefault();
      go(current + 1);
    } else if (["ArrowLeft", "ArrowUp", "PageUp"].includes(e.key)) {
      e.preventDefault();
      go(current - 1);
    } else if (e.key === "Home") {
      e.preventDefault();
      go(0);
    } else if (e.key === "End") {
      e.preventDefault();
      go(count - 1);
    }
  };

  const toggleFull = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else void viewer.current?.requestFullscreen?.().catch(() => {});
  };

  const slide = deck?.slides[current];
  const pad = full ? 0 : 32;
  const fitW =
    deck && stageSize.w > 0
      ? Math.max(120, Math.min(stageSize.w - pad, ((stageSize.h - pad) * deck.width) / deck.height))
      : 0;
  // thumbnails leave most of a narrow canvas to the slide itself
  const thumbW = narrow ? 112 : viewerSize.w < 960 ? 116 : 152;
  const thumbs = deck?.slides.map((s, i) => (
    <li key={s.n}>
      <button
        type="button"
        className="slides-thumb"
        aria-current={i === current ? "true" : undefined}
        aria-label={`Slide ${s.n}${s.title ? `: ${s.title}` : ""}`}
        onClick={() => go(i)}
      >
        <span className="slides-thumb-n">{s.n}</span>
        <span className="slides-thumb-img">
          <SlideCanvas deck={deck} slide={s} width={thumbW} />
          {s.hidden && <span className="slides-thumb-hidden">Hidden</span>}
        </span>
      </button>
    </li>
  ));

  if (error) {
    return (
      <p className="muted canvas-note" role="alert">
        Couldn't read this presentation. Download it to open it in PowerPoint, Keynote or Google Slides.
      </p>
    );
  }

  return (
    <section
      ref={viewer}
      className={`slides-viewer${narrow ? " narrow" : ""}${full ? " full" : ""}`}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: focus lets the arrow keys page through the slides
      tabIndex={0}
      onKeyDown={onKey}
      aria-label="Presentation"
    >
      <div className="viewer-bar" role="toolbar" aria-label="Slides">
        <div className="viewer-group">
          <button
            type="button"
            className="viewer-btn"
            aria-label="Previous slide"
            disabled={current === 0}
            onClick={() => go(current - 1)}
          >
            <Chevron dir="left" />
          </button>
          <span className="viewer-count" aria-live="polite">
            {deck ? `${current + 1} / ${count}` : "…"}
          </span>
          <button
            type="button"
            className="viewer-btn"
            aria-label="Next slide"
            disabled={current >= count - 1}
            onClick={() => go(current + 1)}
          >
            <Chevron dir="right" />
          </button>
        </div>
        <div className="viewer-group">
          {deck?.slides.some((s) => s.notes) && (
            <button
              type="button"
              className="viewer-btn text"
              aria-pressed={notes}
              onClick={() => setNotes((v) => !v)}
            >
              Notes
            </button>
          )}
          <button
            type="button"
            className="viewer-btn text"
            onClick={toggleFull}
            aria-label={full ? "Exit full screen" : "Present full screen"}
          >
            <svg
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              {full ? (
                <path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" />
              ) : (
                <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
              )}
            </svg>
            <span>{full ? "Exit" : "Present"}</span>
          </button>
        </div>
      </div>
      <div className="slides-main">
        {!full && deck && (
          <ol className="slides-rail" ref={rail} aria-label="Slides">
            {thumbs}
          </ol>
        )}
        <div className="slides-stage" ref={stage}>
          {!deck && <p className="muted canvas-note">Loading…</p>}
          {deck && count === 0 && <p className="muted canvas-note">This presentation has no slides.</p>}
          {deck && slide && fitW > 0 && (
            <div
              className="slides-current"
              role="img"
              aria-label={`Slide ${slide.n}${slide.title ? `: ${slide.title}` : ""}`}
            >
              <SlideCanvas deck={deck} slide={slide} width={fitW} />
            </div>
          )}
        </div>
      </div>
      {notes && slide && !full && (
        <div className="slides-notes">
          <span className="tool-label">Notes</span>
          <p>{slide.notes || "No notes on this slide."}</p>
        </div>
      )}
    </section>
  );
}
