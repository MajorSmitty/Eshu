"""Builds Eshu's offline coding reference from official documentation. Run by build.ps1.

Usage: python build_reference.py [folder]   (default .venv/reference)
"""
import html
import re
import sqlite3
import sys
import tarfile
import urllib.request
from pathlib import Path

VERSION = "2"  # raise when sources or parsing change, so build.ps1 rebuilds
# Pinned so every build gets the same pages
SOURCES = {
    "mdn": "https://codeload.github.com/mdn/content/tar.gz/b2fffe0449f6163d7fdb1d66e0169eab93b9c5f3",
    "python": "https://codeload.github.com/python/cpython/tar.gz/refs/tags/v3.12.8",
    "typescript": "https://codeload.github.com/microsoft/TypeScript-Website/tar.gz/0f42ac73308b35e5d595f1a6d8c593e59be05054",
    "postgres": "https://codeload.github.com/postgres/postgres/tar.gz/refs/tags/REL_17_2",
    "powershell": "https://codeload.github.com/MicrosoftDocs/PowerShell-Docs/tar.gz/7fc681d1cd5cfb1a3129621e5be5d53fcee80f66",
    "csharp": "https://codeload.github.com/dotnet/docs/tar.gz/2090bc3bcd15bfc5be7c54351d68e47468af4a55",
    "gospec": "https://codeload.github.com/golang/go/tar.gz/refs/tags/go1.23.9",
    "effectivego": "https://raw.githubusercontent.com/golang/website/821928b3a84aa6ec1bfe648cbfe1c27f556515a5/_content/doc/effective_go.html",
    "rustbook": "https://codeload.github.com/rust-lang/book/tar.gz/0dc9b6b273e51160f839868c1b8287a4e4221cec",
    "rustref": "https://codeload.github.com/rust-lang/reference/tar.gz/e88e83147c199adbf35ebf3619278fb20d310037",
}
NOTICE = """Eshu's coding reference contains documentation from these projects, reformatted for search.

MDN Web Docs, by Mozilla and contributors. CC BY-SA 2.5. https://developer.mozilla.org
  https://creativecommons.org/licenses/by-sa/2.5/
Python documentation, by the Python Software Foundation. PSF License. https://docs.python.org/3.12/license.html
TypeScript documentation, by Microsoft and contributors. CC BY 4.0. https://www.typescriptlang.org
  https://creativecommons.org/licenses/by/4.0/
PostgreSQL documentation, by the PostgreSQL Global Development Group. PostgreSQL License.
  https://www.postgresql.org/about/licence/
PowerShell documentation, by Microsoft and contributors. CC BY 4.0. https://learn.microsoft.com/powershell
C# documentation, by Microsoft and contributors. CC BY 4.0. https://learn.microsoft.com/dotnet/csharp
The Go Programming Language Specification and Effective Go, by The Go Authors. CC BY 4.0, code BSD. https://go.dev/doc
The Rust Programming Language and The Rust Reference, by the Rust project. MIT or Apache 2.0. https://doc.rust-lang.org
"""
CHUNK = 1600


def pieces(text: str):
    """Split a long section on paragraph breaks."""
    block = ""
    for para in re.split(r"\n\s*\n", text.strip()):
        if block and len(block) + len(para) > CHUNK:
            yield block
            block = ""
        block = f"{block}\n\n{para}" if block else para
        while len(block) > CHUNK * 2:
            yield block[:CHUNK * 2]
            block = block[CHUNK * 2:]
    if block:
        yield block


def markdown_sections(title: str, text: str):
    heading, lines, fenced = title, [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else re.match(r"#{1,4}\s+(.*)", line)
        if match:
            yield heading, "\n".join(lines)
            heading, lines = f"{title} - {match[1].strip('` ')}", []
        else:
            lines.append(line)
    yield heading, "\n".join(lines)


def front_matter(text: str) -> tuple[dict, str]:
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not match:
        return {}, text
    meta = dict(line.split(":", 1) for line in match[1].split("\n") if re.match(r"\w[\w-]*:", line))
    return {k: v.strip().strip("\"'") for k, v in meta.items()}, text[match.end():]


def macros(text: str) -> str:
    """MDN's {{jsxref("Array")}} style links become their text; other macros are dropped."""
    def swap(match):
        if not match[1].lower().endswith(("xref", "glossary")):
            return ""
        args = re.findall(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'', match[2] or "")
        args = ["".join(a) for a in args]
        return (args[1] if len(args) > 1 and args[1] else args[0].split("/")[-1]) if args else ""
    text = re.sub(r"\{\{\s*(\w+)\s*(?:\((.*?)\))?\s*\}\}", swap, text)
    return re.sub(r"\[([^\]]+)\]\((?:/|https?:)[^)]*\)", r"\1", text)


def mdn(path: str, text: str):
    match = re.match(r"files/en-us/web/(javascript|typescript|css|html|api)/.*index\.md$", path)
    if not match:
        return
    meta, body = front_matter(text)
    lang = "html-css" if match[1] in ("css", "html") else "javascript"
    title = meta.get("title", "")
    for heading, section in markdown_sections(title, macros(body)):
        if not heading.endswith(("Specifications", "Browser compatibility", "See also")):
            yield lang, heading, section, "https://developer.mozilla.org/en-US/docs/" + meta.get("slug", "")


def typescript(path: str, text: str):
    match = re.match(r"packages/(documentation|tsconfig-reference)/copy/en/(.+)\.md$", path)
    if not match or match[2].startswith(("release-notes", "handbook-v1")):
        return
    meta, body = front_matter(text)
    title = "TypeScript: " + meta.get("title", meta.get("display", match[2].split("/")[-1]))
    for heading, section in markdown_sections(title, body):
        yield "typescript", heading, section, "https://www.typescriptlang.org/docs/"


def python(path: str, text: str):
    match = re.match(r"Doc/(library|reference|tutorial|howto)/(.+)\.rst$", path)
    if not match:
        return
    url = f"https://docs.python.org/3.12/{match[1]}/{match[2]}.html"
    text = re.sub(r":(?:[a-z]+:)?[a-z]+:`[~!]?([^`<]+?)(?:\s*<[^>]*>)?`", r"\1", text)
    text = re.sub(r"^\s*\.\. (index|versionadded|versionchanged|audit-event|highlight|sectionauthor|moduleauthor)::.*(\n[ \t]+\S.*)*", "", text, flags=re.M)
    lines = text.split("\n")
    module = match[2].split("/")[-1]
    title, heading, body = module, module, []
    for i, line in enumerate(lines):
        under = lines[i + 1] if i + 1 < len(lines) else ""
        api = re.match(r"\s*\.\. (?:py:)?(function|method|class|exception|data|attribute|classmethod|staticmethod|decorator)::\s+(.*)", line)
        if line.strip() and re.fullmatch(r"([=\-~^*#])\1{2,}", under.strip()) and len(under.strip()) >= len(line.strip()) - 2:
            yield "python", heading, "\n".join(body), url
            title = line.strip().replace("``", "")
            heading, body = f"{module} - {title}", []
        elif api:
            yield "python", heading, "\n".join(body), url
            heading, body = f"{module} - {api[2].strip()}", [api[2].strip()]
        elif not re.fullmatch(r"([=\-~^*#])\1{2,}", line.strip()) and not line.strip().startswith(".. _"):
            body.append(line)
    yield "python", heading, "\n".join(body), url


def postgres(path: str, text: str):
    if not re.match(r"doc/src/sgml/(ref/)?[\w-]+\.sgml$", path) or "release" in path:
        return
    text = re.sub(r"<!--.*?-->|<indexterm[^>]*>.*?</indexterm>", "", text, flags=re.S)
    for part in re.split(r"(?=<(?:sect1|sect2|refentry|chapter)\b)", text):
        found = re.search(r"<(?:refentrytitle|title)>(.*?)</(?:refentrytitle|title)>", part, re.S)
        if not found:
            continue
        clean = lambda value: html.unescape(re.sub(r"<[^>]+>", "", value))
        yield "sql", "PostgreSQL: " + " ".join(clean(found[1]).split()), clean(part), "https://www.postgresql.org/docs/17/"


def markdown_docs(lang: str, label: str, wanted: str, url: str):
    """A parser for a documentation project kept as Markdown files."""
    def parse(path: str, text: str):
        if not re.match(wanted, path):
            return
        meta, body = front_matter(text)
        first = re.search(r"^#{1,2}\s+(.+)$", body, re.M)
        name = meta.get("title") or (first[1] if first else path.rsplit("/", 1)[-1].removesuffix(".md"))
        body = re.sub(r"<!--.*?-->|^:::.*$|^\s*\[!\w+\].*$", "", body, flags=re.S | re.M) if "<!--" in body else \
            re.sub(r"^:::.*$", "", body, flags=re.M)
        title = f"{label}: {name.strip('` ')}"
        for heading, section in markdown_sections(title, re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", body)):
            if not heading.endswith("See also"):
                yield lang, heading, section, url
    return parse


def go_pages(label: str, url: str):
    def parse(path: str, text: str):
        if not path.endswith(("doc/go_spec.html", "effective_go.html")):
            return
        for part in re.split(r"(?=<h[23]\b)", text):
            found = re.match(r"<h[23][^>]*>(.*?)</h[23]>", part, re.S)
            strip = lambda value: html.unescape(re.sub(r"<[^>]+>", "", value))
            title = f"{label}: {strip(found[1]).strip()}" if found else label
            yield "go", title, strip(part), url
    return parse


PARSERS = {
    "mdn": mdn, "python": python, "typescript": typescript, "postgres": postgres,
    "powershell": markdown_docs("powershell", "PowerShell", r"reference/(7\.4|docs-conceptual)/.+\.md$",
                                "https://learn.microsoft.com/powershell/"),
    "csharp": markdown_docs("csharp", "C#", r"docs/csharp/(?!.*(whats-new|includes)/).+\.md$",
                            "https://learn.microsoft.com/dotnet/csharp/"),
    "gospec": go_pages("Go spec", "https://go.dev/ref/spec"),
    "effectivego": go_pages("Effective Go", "https://go.dev/doc/effective_go"),
    "rustbook": markdown_docs("rust", "Rust Book", r"src/.+\.md$", "https://doc.rust-lang.org/book/"),
    "rustref": markdown_docs("rust", "Rust Reference", r"src/.+\.md$", "https://doc.rust-lang.org/reference/"),
}


def documents(name: str, url: str, cache: Path):
    """(path, text) for every documentation file in a source, downloading it the first time."""
    single = url.endswith(".html")
    archive = cache / f"{name}-{url.rsplit('/', 1)[-1]}{'' if single else '.tar.gz'}"
    if not archive.exists():
        print(f"Downloading the {name} documentation...")
        temp = archive.with_name(archive.name + ".part")
        urllib.request.urlretrieve(url, temp)
        temp.replace(archive)
    if single:
        yield url.rsplit("/", 1)[-1], archive.read_text(encoding="utf-8", errors="replace")
        return
    with tarfile.open(archive) as tar:
        for member in tar:
            if member.isfile() and member.name.endswith((".md", ".rst", ".sgml", "go_spec.html")):
                yield member.name.split("/", 1)[1], tar.extractfile(member).read().decode("utf-8", "replace").replace("\r\n", "\n")


def build(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = folder / "version.txt"
    if (folder / "reference.db").exists() and stamp.exists() and stamp.read_text() == VERSION:
        print("Coding reference is up to date.")
        return
    cache = folder.parent / "reference-downloads"
    cache.mkdir(exist_ok=True)
    part = folder / "reference.db.part"
    part.unlink(missing_ok=True)
    db = sqlite3.connect(part)
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(title, body, lang UNINDEXED, url UNINDEXED, tokenize='porter unicode61')")
    for name, url in SOURCES.items():
        count = 0
        for path, text in documents(name, url, cache):
            for lang, title, body, link in PARSERS[name](path, text):
                for block in pieces(body):
                    if len(block) > 60:
                        db.execute("INSERT INTO docs VALUES (?,?,?,?)", (title[:200], block, lang, link))
                        count += 1
        if not count:
            raise SystemExit(f"No pages were read from {name}. The source layout may have changed.")
        print(f"  {name}: {count} sections")
    db.execute("INSERT INTO docs(docs) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")
    db.close()
    part.replace(folder / "reference.db")
    (folder / "NOTICE.txt").write_text(NOTICE, encoding="utf-8")
    stamp.write_text(VERSION)


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else ".venv/reference"))
