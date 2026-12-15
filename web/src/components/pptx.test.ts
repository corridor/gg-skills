import { strToU8, zipSync } from "fflate";
import { readDeck } from "./pptx";

const NS =
  'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"';
const RELS = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"';
const T = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const rel = (id: string, type: string, target: string) =>
  `<Relationship Id="${id}" Type="${T}/${type}" Target="${target}"/>`;

/** A one-slide deck: a title placeholder placed by its layout, a theme-coloured card, a picture and a table. */
function deck(): ArrayBuffer {
  const files: Record<string, string> = {
    "ppt/presentation.xml": `<p:presentation ${NS}><p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/></p:presentation>`,
    "ppt/_rels/presentation.xml.rels": `<Relationships ${RELS}>${rel("rId2", "slide", "slides/slide1.xml")}</Relationships>`,
    "ppt/slides/slide1.xml": `<p:sld ${NS}><p:cSld><p:spTree>
      <p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:spPr/>
        <p:txBody><a:bodyPr/><a:p><a:r><a:rPr lang="en-US"/><a:t>Quarterly review</a:t></a:r></a:p></p:txBody></p:sp>
      <p:sp><p:nvSpPr><p:cNvPr id="3" name="Card"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="952500" y="1905000"/><a:ext cx="1905000" cy="952500"/></a:xfrm><a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom>
        <a:solidFill><a:schemeClr val="accent1"><a:lumMod val="50000"/></a:schemeClr></a:solidFill></p:spPr>
        <p:txBody><a:bodyPr anchor="ctr"/><a:p><a:pPr algn="ctr"/><a:r><a:rPr sz="2400" b="1"><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></a:rPr><a:t>42%</a:t></a:r></a:p></p:txBody></p:sp>
      <p:pic><p:nvPicPr><p:cNvPr id="4" name="Logo"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="rId9"/></p:blipFill>
        <p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="95250" cy="95250"/></a:xfrm></p:spPr></p:pic>
      <p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="5" name="Table"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>
        <p:xfrm><a:off x="0" y="4762500"/><a:ext cx="1905000" cy="476250"/></p:xfrm>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1"/>
        <a:tblGrid><a:gridCol w="952500"/><a:gridCol w="952500"/></a:tblGrid>
        <a:tr h="476250"><a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>Region</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>
        <a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>Revenue</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc></a:tr>
        </a:tbl></a:graphicData></a:graphic></p:graphicFrame>
    </p:spTree></p:cSld></p:sld>`,
    "ppt/slides/_rels/slide1.xml.rels": `<Relationships ${RELS}>${rel("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")}${rel("rId9", "image", "../media/image1.png")}</Relationships>`,
    "ppt/slideLayouts/slideLayout1.xml": `<p:sldLayout ${NS}><p:cSld><p:spTree>
      <p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="476250" y="285750"/><a:ext cx="9525000" cy="952500"/></a:xfrm></p:spPr>
        <p:txBody><a:bodyPr anchor="b"/><a:p><a:r><a:t>Click to add title</a:t></a:r></a:p></p:txBody></p:sp>
    </p:spTree></p:cSld></p:sldLayout>`,
    "ppt/slideLayouts/_rels/slideLayout1.xml.rels": `<Relationships ${RELS}>${rel("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")}</Relationships>`,
    "ppt/slideMasters/slideMaster1.xml": `<p:sldMaster ${NS}><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="101828"/></a:solidFill></p:bgPr></p:bg><p:spTree/></p:cSld>
      <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1"/>
      <p:txStyles><p:titleStyle><a:lvl1pPr algn="l"><a:defRPr sz="4000" b="1"><a:solidFill><a:schemeClr val="tx2"/></a:solidFill><a:latin typeface="+mj-lt"/></a:defRPr></a:lvl1pPr></p:titleStyle><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>`,
    "ppt/slideMasters/_rels/slideMaster1.xml.rels": `<Relationships ${RELS}>${rel("rId1", "theme", "../theme/theme1.xml")}</Relationships>`,
    "ppt/theme/theme1.xml": `<a:theme ${NS}><a:themeElements><a:clrScheme name="t">
      <a:dk1><a:srgbClr val="000000"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="1F3A5F"/></a:dk2><a:lt2><a:srgbClr val="EEEEEE"/></a:lt2>
      <a:accent1><a:srgbClr val="2060C0"/></a:accent1></a:clrScheme>
      <a:fontScheme name="f"><a:majorFont><a:latin typeface="Georgia"/></a:majorFont><a:minorFont><a:latin typeface="Inter"/></a:minorFont></a:fontScheme>
      </a:themeElements></a:theme>`,
  };
  const zip = Object.fromEntries(Object.entries(files).map(([k, v]) => [k, strToU8(v)]));
  zip["ppt/media/image1.png"] = new Uint8Array([0x89, 0x50, 0x4e, 0x47]);
  return zipSync(zip).buffer as ArrayBuffer;
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:picture");
  URL.revokeObjectURL = vi.fn();
});

test("reads a slide's size, background and shapes with what they inherit", () => {
  const { width, height, slides, urls } = readDeck(deck());
  expect([width, height]).toEqual([1280, 720]);
  expect(slides).toHaveLength(1);
  const [slide] = slides;
  expect(slide.background).toBe("rgb(16, 24, 40)");
  expect(slide.title).toBe("Quarterly review");

  const [title, card, picture, table] = slide.elements;
  // the title takes its place and anchor from the layout, and its look from the master's title style
  expect(title.kind === "shape" && title.box).toMatchObject({ x: 476250, y: 285750, w: 9525000 });
  if (title.kind !== "shape" || !title.text) throw new Error("title has no text");
  expect(title.text.anchor).toBe("b");
  expect(title.text.paras[0].runs[0]).toMatchObject({
    text: "Quarterly review",
    size: 40,
    bold: true,
    color: "rgb(31, 58, 95)",
    font: "Georgia",
  });

  if (card.kind !== "shape" || !card.text) throw new Error("card is not a shape");
  expect(card.geom).toBe("roundRect");
  // accent1 (#2060C0) at half its lightness
  expect(card.fill).toBe("rgb(16, 48, 96)");
  expect(card.text.anchor).toBe("ctr");
  expect(card.text.paras[0]).toMatchObject({ align: "center" });
  expect(card.text.paras[0].runs[0]).toMatchObject({
    text: "42%",
    size: 24,
    bold: true,
    color: "rgb(255, 255, 255)",
  });

  expect(picture).toMatchObject({ kind: "picture", src: "blob:picture" });
  expect(urls).toEqual(["blob:picture"]);

  if (table.kind !== "table") throw new Error("not a table");
  expect(table.cols).toEqual([100, 100]);
  expect(table.rows[0].cells.map((c) => c.text.paras[0].runs[0].text)).toEqual(["Region", "Revenue"]);
  // a header row with no fill of its own takes the theme's accent
  expect(table.rows[0].cells[0].fill).toBe("#2060C0");
});

test("a file that isn't a presentation is refused", () => {
  const notDeck = zipSync({ "word/document.xml": strToU8("<w/>") }).buffer as ArrayBuffer;
  expect(() => readDeck(notDeck)).toThrow();
});
