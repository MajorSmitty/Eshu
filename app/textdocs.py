"""Convert text, Markdown, HTML and Word documents without any outside programs.

Everything is read into a list of simple blocks, then written out. Images, scripts
and linked files are never loaded.
"""
import html
import io
import re
from html.parser import HTMLParser

SOURCES = {"md", "markdown", "txt", "html", "htm", "docx"}
TARGETS = ["pdf", "docx", "html", "md", "txt"]
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _to_html(data: bytes, ext: str) -> str:
    if ext == "docx":
        return _docx_to_html(data)
    text = _CONTROL.sub("", data.decode("utf-8-sig", errors="replace")).replace("\r\n", "\n")
    if ext in ("html", "htm"):
        return text
    if ext == "txt":
        return "".join(f"<p>{html.escape(part).replace(chr(10), '<br>')}</p>" for part in re.split(r"\n\s*\n", text) if part.strip())
    from markdown_it import MarkdownIt
    return MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"]).render(text)


def _docx_to_html(data: bytes) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    document = Document(io.BytesIO(data))

    def runs(paragraph):
        out = ""
        for item in paragraph.iter_inner_content():
            linked = hasattr(item, "address")
            for run in (item.runs if linked else [item]):
                text = html.escape(run.text).replace("\n", "<br>")
                if run.bold:
                    text = f"<b>{text}</b>"
                if run.italic:
                    text = f"<i>{text}</i>"
                out += f'<a href="{html.escape(item.address)}">{text}</a>' if linked and item.address else text
        return out

    parts = []
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            p = Paragraph(child, document)
            style = (p.style.name if p.style is not None else "") or ""
            heading = re.match(r"Heading (\d)", style)
            if not p.text.strip():
                continue
            if heading or style == "Title":
                level = min(int(heading[1]), 6) if heading else 1
                parts.append(f"<h{level}>{runs(p)}</h{level}>")
            elif style.startswith("List"):
                tag = "ol" if "Number" in style else "ul"
                parts.append(f"<{tag}><li>{runs(p)}</li></{tag}>")
            else:
                parts.append(f"<p>{runs(p)}</p>")
        elif child.tag.endswith("}tbl"):
            rows = "".join("<tr>" + "".join(f"<td>{html.escape(c.text)}</td>" for c in row.cells) + "</tr>"
                           for row in Table(child, document).rows)
            parts.append(f"<table>{rows}</table>")
    return "".join(parts)


class _Reader(HTMLParser):
    """HTML to blocks: {"kind", "runs"} or {"kind": "table", "rows"}."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.runs, self.lists = [], [], []
        self.kind, self.table, self.cell = "p", None, None
        self.bold = self.italic = self.code = self.quote = self.skip = 0
        self.pre, self.href = False, None

    def flush(self):
        if self.cell is not None:
            return
        if any(r[0].strip() for r in self.runs):
            kind = "quote" if self.quote and self.kind == "p" else self.kind
            self.blocks.append({"kind": kind, "runs": self.runs, "depth": max(len(self.lists) - 1, 0)})
        self.runs, self.kind = [], "p"

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "title", "template"):
            self.skip += 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush(); self.kind = tag
        elif tag in ("p", "div", "section", "article", "header", "footer"):
            if self.kind not in ("ul", "ol"):
                self.flush()
        elif tag in ("ul", "ol"):
            self.flush(); self.lists.append(tag)
        elif tag == "li":
            self.flush(); self.kind = self.lists[-1] if self.lists else "ul"
        elif tag == "blockquote":
            self.flush(); self.quote += 1
        elif tag == "pre":
            self.flush(); self.kind, self.pre = "pre", True
        elif tag == "br":
            self.add("\n")
        elif tag == "hr":
            self.flush(); self.blocks.append({"kind": "hr", "runs": []})
        elif tag == "table" and self.table is None:
            self.flush(); self.table = []
        elif tag == "tr" and self.table is not None:
            self.table.append([])
        elif tag in ("td", "th") and self.table:
            self.cell = []
        elif tag in ("b", "strong"):
            self.bold += 1
        elif tag in ("i", "em"):
            self.italic += 1
        elif tag == "code":
            self.code += 1
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            self.href = href if href.startswith(("http://", "https://", "mailto:")) else None
        elif tag == "img":
            self.add(dict(attrs).get("alt") or "")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "title", "template"):
            self.skip = max(self.skip - 1, 0)
        elif tag in ("ul", "ol"):
            self.flush()
            if self.lists:
                self.lists.pop()
        elif tag == "blockquote":
            self.flush(); self.quote = max(self.quote - 1, 0)
        elif tag == "pre":
            self.flush(); self.pre = False
        elif tag in ("td", "th") and self.cell is not None:
            self.table[-1].append("".join(r[0] for r in self.cell).strip()); self.cell = None
        elif tag == "table" and self.table is not None:
            rows = [r for r in self.table if r]
            self.table, self.cell = None, None
            if rows:
                self.blocks.append({"kind": "table", "rows": rows, "runs": []})
        elif tag in ("b", "strong"):
            self.bold = max(self.bold - 1, 0)
        elif tag in ("i", "em"):
            self.italic = max(self.italic - 1, 0)
        elif tag == "code":
            self.code = max(self.code - 1, 0)
        elif tag == "a":
            self.href = None
        elif re.fullmatch(r"h[1-6]|p|li|div", tag):
            self.flush()

    def add(self, text):
        run = (text, bool(self.bold), bool(self.italic), bool(self.code), self.href)
        (self.cell if self.cell is not None else self.runs).append(run)

    def handle_data(self, data):
        if self.skip:
            return
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
            if not data.strip() and not self.runs and self.cell is None:
                return
        self.add(data)


def _blocks(data: bytes, ext: str) -> list[dict]:
    reader = _Reader()
    reader.feed(_to_html(data, ext))
    reader.close()
    reader.flush()
    return reader.blocks


def _html(blocks) -> str:
    def inline(runs):
        out = ""
        for text, bold, italic, code, href in runs:
            piece = html.escape(text).replace("\n", "<br>")
            for on, tag in ((code, "code"), (italic, "i"), (bold, "b")):
                if on:
                    piece = f"<{tag}>{piece}</{tag}>"
            out += f'<a href="{html.escape(href)}">{piece}</a>' if href else piece
        return out

    out, open_list = [], None
    for block in blocks:
        kind = block["kind"]
        if open_list and kind != open_list:
            out.append(f"</{open_list}>"); open_list = None
        if kind in ("ul", "ol"):
            if not open_list:
                out.append(f"<{kind}>"); open_list = kind
            out.append(f"<li>{inline(block['runs'])}</li>")
        elif kind == "table":
            out.append("<table>" + "".join(
                "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>" for row in block["rows"]) + "</table>")
        elif kind == "hr":
            out.append("<hr>")
        elif kind == "pre":
            out.append(f"<pre>{html.escape(''.join(r[0] for r in block['runs']))}</pre>")
        elif kind == "quote":
            out.append(f"<blockquote><p>{inline(block['runs'])}</p></blockquote>")
        else:
            out.append(f"<{kind}>{inline(block['runs'])}</{kind}>")
    if open_list:
        out.append(f"</{open_list}>")
    return "\n".join(out)


CSS = ("body{font-family:sans-serif;font-size:11pt;line-height:1.35} pre,code{font-family:monospace;font-size:9.5pt}"
       "pre{white-space:pre-wrap;background-color:#f2f2f2;padding:6px} td{border:1px solid #999;padding:3px 6px}"
       "blockquote{margin-left:14px;color:#555}")


def _pdf(blocks) -> bytes:
    import pymupdf
    story = pymupdf.Story(_html(blocks) or "<p></p>", user_css=CSS)
    out = io.BytesIO()
    writer = pymupdf.DocumentWriter(out)
    page = pymupdf.paper_rect("letter")
    more, pages = 1, 0
    while more and pages < 2000:
        device = writer.begin_page(page)
        more, _ = story.place(page + (54, 54, -54, -54))
        story.draw(device)
        writer.end_page()
        pages += 1
    writer.close()
    return out.getvalue()


def _docx(blocks) -> bytes:
    from docx import Document
    document = Document()
    for block in blocks:
        kind, runs = block["kind"], block["runs"]
        if kind == "table":
            width = max(len(r) for r in block["rows"])
            table = document.add_table(rows=len(block["rows"]), cols=width, style="Table Grid")
            for y, row in enumerate(block["rows"]):
                for x, value in enumerate(row):
                    table.cell(y, x).text = _CONTROL.sub("", value)
            continue
        if kind in ("ul", "ol"):
            level = min(block.get("depth", 0), 2)
            style = ("List Bullet" if kind == "ul" else "List Number") + (f" {level + 1}" if level else "")
            paragraph = document.add_paragraph(style=style)
        elif re.fullmatch(r"h[1-6]", kind):
            paragraph = document.add_heading(level=int(kind[1]))
        else:
            paragraph = document.add_paragraph(style="Quote" if kind == "quote" else None)
        for text, bold, italic, code, href in runs:
            if href and href.removeprefix("mailto:") != text:
                text = f"{text} ({href})"
            run = paragraph.add_run(_CONTROL.sub("", text))
            run.bold, run.italic = bold or None, italic or None
            if code or kind == "pre":
                run.font.name = "Consolas"
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _text(blocks, markdown: bool) -> bytes:
    def inline(runs):
        out = ""
        for text, bold, italic, code, href in runs:
            core = text.strip()
            if markdown and core:
                marked = core
                if code:
                    marked = f"`{marked}`"
                if italic:
                    marked = f"*{marked}*"
                if bold:
                    marked = f"**{marked}**"
                if href:
                    marked = f"[{marked}]({href})"
                text = text.replace(core, marked, 1)
            elif href and href.removeprefix("mailto:") != core:
                text = f"{text} ({href})"
            out += text
        return out.strip()

    out, number, previous = [], 0, None
    for block in blocks:
        kind = block["kind"]
        number = number + 1 if kind == "ol" else 0
        if kind == "table":
            rows = block["rows"]
            if markdown:
                lines = ["| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in rows]
                lines.insert(1, "|" + " --- |" * len(rows[0]))
            else:
                lines = ["\t".join(r) for r in rows]
            piece = "\n".join(lines)
        elif kind == "hr":
            piece = "---"
        elif kind == "pre":
            code = "".join(r[0] for r in block["runs"]).rstrip("\n")
            piece = f"```\n{code}\n```" if markdown else code
        else:
            piece = inline(block["runs"])
            if kind in ("ul", "ol"):
                piece = "  " * block.get("depth", 0) + (f"{number}. " if kind == "ol" else "- ") + piece
            elif markdown and re.fullmatch(r"h[1-6]", kind):
                piece = "#" * int(kind[1]) + " " + piece
            elif markdown and kind == "quote":
                piece = "> " + piece
        if out:
            out.append("\n" if kind == previous and kind in ("ul", "ol") else "\n\n")
        out.append(piece)
        previous = kind
    return ("".join(out) + "\n").encode("utf-8")


def convert_text(data: bytes, ext: str, to: str) -> bytes:
    blocks = _blocks(data, ext)
    if to == "pdf":
        return _pdf(blocks)
    if to == "docx":
        return _docx(blocks)
    if to == "html":
        return f'<!doctype html>\n<meta charset="utf-8">\n<style>{CSS}</style>\n{_html(blocks)}\n'.encode("utf-8")
    return _text(blocks, markdown=to == "md")
