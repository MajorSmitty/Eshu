"""File conversion: images, audio, video, office files, markup, data and PDF."""
import csv, io, json, logging, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from app.auth import require_user
from app.features import read_upload
from app.config import MAX_UPLOAD_BYTES
from app.textdocs import SOURCES as TEXT_SOURCES, TARGETS as TEXT_TARGETS, convert_text

router = APIRouter(prefix="/api")
IMAGE = {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "ico"}
PHONE_IMAGE = {"heic", "heif"}  # read only
AUDIO = {"mp3", "wav", "ogg", "flac", "m4a", "aac"}
VIDEO = {"mp4", "mkv", "mov", "webm", "avi"}
MEDIA = AUDIO | VIDEO
OFFICE = {"doc", "docx", "odt", "rtf", "xls", "xlsx", "ods", "ppt", "pptx", "odp"}
SAME = {"htm": "html", "markdown": "md", "jpeg": "jpg"}
MAX_PNG_PAGES = 300


class Problem(ValueError):
    """A failure that can be explained to the person as it is."""


def run(*cmd, cwd):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, timeout=600,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def office_installed() -> bool:
    return bool(shutil.which("soffice"))


def kind_of(ext: str) -> str:
    if ext in IMAGE | PHONE_IMAGE:
        return "image"
    if ext in AUDIO:
        return "audio"
    if ext in VIDEO:
        return "video"
    return "pdf" if ext == "pdf" else "document"


def targets(ext: str) -> list[str]:
    """What a file type can become on this computer."""
    out: list[str] = []
    office = office_installed()
    if ext in IMAGE | PHONE_IMAGE:
        out = ["jpg", "png", "webp", "pdf", "gif", "bmp", "tiff", "ico"] + (["mp4"] if ext == "gif" else [])
    elif ext in AUDIO:
        out = ["mp3", "wav", "m4a", "ogg", "flac", "aac"]
    elif ext in VIDEO:
        out = ["mp4", "mkv", "mov", "webm", "avi", "gif", "mp3", "wav", "m4a"]
    elif ext == "pdf":
        return ["docx", "txt", "png", "pdf"]  # pdf keeps only the chosen pages
    elif ext == "json":
        out = ["csv"]
    elif ext == "csv":
        out = ["json"] + (["xlsx", "pdf"] if office else [])
    elif ext in TEXT_SOURCES:
        out = list(TEXT_TARGETS)
        if ext == "docx":  # page layout needs LibreOffice
            out = ["html", "md", "txt"] + (["pdf", "odt", "rtf"] if office else [])
    elif office and ext in {"doc", "odt", "rtf"}:
        out = ["pdf", "docx", "odt", "txt", "html"]
    elif office and ext in {"xls", "xlsx", "ods"}:
        out = ["pdf", "xlsx", "csv", "html"]
    elif office and ext in {"ppt", "pptx", "odp"}:
        out = ["pdf", "pptx"]
    return [t for t in out if t != ext and t != SAME.get(ext)]


def refuse_links(data: bytes):
    """Office files can pull in other files from the server, so linked content is refused."""
    if not data.startswith(b"PK"):
        if b"INCLUDE" in data:
            raise ValueError("linked content")
        return
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                xml = z.read(name)
                linked = any(b'TargetMode="External"' in tag and b"/hyperlink" not in tag
                             for tag in re.findall(rb"<Relationship [^>]*>", xml))
                if linked or re.search(rb'xlink:href="(file:|/|\.\./\.\.)', xml) or b"INCLUDE" in xml:
                    raise ValueError("linked content")


def page_numbers(text: str, count: int) -> list[int]:
    """"1-3, 5" -> [0, 1, 2, 4]."""
    chosen: list[int] = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        found = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        first, last = (int(found[1]), int(found[2] or found[1])) if found else (0, 0)
        if not found or first < 1 or last < first or last > count:
            raise Problem(f"Pages should look like 1-3, 5. This PDF has {count} page(s).")
        chosen += range(first - 1, last)
    if not chosen:
        raise Problem("Enter the pages to keep, such as 1-3, 5.")
    return chosen


def open_pdf(data: bytes):
    import pymupdf
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise Problem("That PDF is damaged or isn't really a PDF.")
    if doc.needs_pass:
        raise Problem("That PDF is password protected. Remove the password first.")
    return doc


def open_image(data: bytes):
    from PIL import Image
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except ImportError:
        pass
    try:
        return Image.open(io.BytesIO(data))
    except Exception:
        raise Problem("That file isn't a readable image, or it's damaged.")


def fit(frame, to: str, max_size: int):
    """Upright, no bigger than asked, and in a colour mode the new format can hold."""
    from PIL import Image, ImageOps
    frame = ImageOps.exif_transpose(frame).convert("RGBA")
    if max_size:
        frame.thumbnail((max_size, max_size))
    if to in ("jpg", "jpeg", "bmp", "pdf"):  # no transparency: put it on white, not black
        page = Image.new("RGB", frame.size, "white")
        page.paste(frame, mask=frame.getchannel("A"))
        return page
    return frame


def convert_image(data: bytes, to: str, out: Path, opts: dict) -> None:
    from PIL import ImageSequence
    img = open_image(data)
    size = opts.get("max_size", 0)
    extra = {"quality": opts["quality"]} if opts.get("quality") and to in ("jpg", "jpeg", "webp") else {}
    if getattr(img, "n_frames", 1) > 1 and to in ("gif", "webp"):
        frames, times = [], []
        for frame in ImageSequence.Iterator(img):
            times.append(frame.info.get("duration", 100))
            frames.append(fit(frame.copy(), to, size))
        if to == "gif":
            extra["disposal"] = 2
        frames[0].save(out, save_all=True, append_images=frames[1:], duration=times, loop=img.info.get("loop", 0), **extra)
        return
    fit(img, to, size).save(out, **extra)


def convert_media(src: Path, ext: str, out: Path, to: str, opts: dict) -> None:
    args = ["ffmpeg", "-nostdin", "-protocol_whitelist", "file", "-i", src.name]
    size = opts.get("max_size", 0)
    if to in AUDIO:
        args += ["-vn"]
        if opts.get("bitrate") and to in ("mp3", "m4a", "aac", "ogg"):
            args += ["-b:a", f"{opts['bitrate']}k"]
    elif to == "gif":
        args += ["-vf", f"fps=12,scale='min({size or 480},iw)':-2:flags=lanczos", "-loop", "0"]
    else:
        if size or ext == "gif":  # most video formats need even dimensions
            args += ["-vf", f"scale='trunc(min({size or 100000},iw)/2)*2':-2"]
        if ext == "gif":
            args += ["-pix_fmt", "yuv420p"]
    try:
        run(*args, out.name, cwd=src.parent)
    except subprocess.TimeoutExpired:
        raise Problem("That took longer than 10 minutes, so Eshu stopped it. Try a shorter file.")
    except subprocess.CalledProcessError as error:
        said = (error.stderr or b"").decode(errors="replace")
        if "does not contain any stream" in said:
            raise Problem("That file has no sound to take out." if to in AUDIO else "That file has no picture to convert.")
        raise Problem("FFmpeg couldn't read that file. It may be damaged or use an unusual format.")


def scanned_text(data: bytes) -> str:
    from app.ocr import read_pdf
    try:
        text = read_pdf(data)
    except Exception:
        text = ""
    if not text.strip():
        raise Problem("This PDF is scanned pictures with no text. Reading it needs Ollama running with a model that can see images.")
    return text


def convert_bytes(data: bytes, ext: str, to: str, tmp: Path, opts: dict | None = None) -> bytes:
    opts = opts or {}
    src, out = tmp / f"in.{ext}", tmp / f"out.{to}"
    if ext == to and ext != "pdf":
        return data
    if to not in targets(ext):
        raise Problem(f"Eshu can't turn {ext.upper()} into {to.upper()}.")
    if ext in TEXT_SOURCES and to in TEXT_TARGETS and not (ext == "docx" and to == "pdf"):
        return convert_text(data, ext, to)
    if ext == "pdf":
        doc = open_pdf(data)
        if opts.get("pages"):
            doc.select(page_numbers(opts["pages"], len(doc)))
            data = doc.tobytes(garbage=3)
        elif to == "pdf":
            raise Problem("Enter the pages to keep, such as 1-3, 5.")
        if to == "pdf":
            return data
        if to == "txt":
            text = "\n".join(p.get_text() for p in doc)
            return (text if text.strip() else scanned_text(data)).encode()
        if to == "png":
            if len(doc) > MAX_PNG_PAGES:
                raise Problem(f"This PDF has {len(doc)} pages. Choose up to {MAX_PNG_PAGES} at a time in Pages.")
            images = [page.get_pixmap(dpi=150).tobytes("png") for page in doc]
            if len(images) == 1:
                return images[0]
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for i, image in enumerate(images, 1):
                    z.writestr(f"page-{i:03}.png", image)
            return buf.getvalue()
    if ext in IMAGE | PHONE_IMAGE and to in IMAGE | {"pdf"}:
        convert_image(data, to, out, opts)
        return out.read_bytes()
    src.write_bytes(data)
    if (ext in MEDIA or ext == "gif") and to in MEDIA | {"gif"}:
        convert_media(src, ext, out, to, opts)
    elif ext == "pdf" and to == "docx":
        from pdf2docx import Converter
        cv = Converter(str(src))
        cv.convert(str(out))
        cv.close()
    elif ext == "csv" and to == "json":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:  # Excel on Windows often saves this way
            text = data.decode("cp1252", errors="replace")
        return json.dumps(list(csv.DictReader(io.StringIO(text))), indent=1, ensure_ascii=False).encode()
    elif ext == "json" and to == "csv":
        try:
            rows = json.loads(data.decode("utf-8-sig"))
        except ValueError:
            raise Problem("That file isn't valid JSON.")
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
            raise Problem("CSV needs a JSON list of objects, such as [{\"name\": \"A\"}, {\"name\": \"B\"}].")
        buf = io.StringIO()
        w = csv.DictWriter(buf, list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in r.items()} for r in rows)
        return buf.getvalue().encode("utf-8-sig")
    elif ext in OFFICE | {"csv", "txt"} and to in OFFICE | {"pdf", "csv", "txt", "html"}:
        try:
            refuse_links(data)
        except ValueError:
            raise Problem("That file pulls in content from somewhere else, so Eshu won't open it.")
        out = tmp / f"in.{to}"
        run("soffice", "--headless", f"-env:UserInstallation={(tmp / 'profile').as_uri()}", "--convert-to", to, src.name, cwd=tmp)
    else:
        raise Problem(f"Eshu can't turn {ext.upper()} into {to.upper()}.")
    return out.read_bytes()


def combine_pdf(files: list[tuple[str, bytes]]) -> bytes:
    """Images and PDFs, in the order given, as one PDF."""
    import pymupdf
    whole = pymupdf.open()
    for name, data in files:
        ext = Path(name).suffix.lower().lstrip(".")
        try:
            if ext == "pdf":
                whole.insert_pdf(open_pdf(data))
            elif ext in IMAGE | PHONE_IMAGE:
                page = io.BytesIO()
                fit(open_image(data), "pdf", 0).save(page, "PDF", resolution=150)
                whole.insert_pdf(open_pdf(page.getvalue()))
            else:
                raise Problem("Only PDFs and pictures can be combined.")
        except Problem as error:
            raise Problem(f"{name}: {error}")
    return whole.tobytes(garbage=3, deflate=True)


def download(result: bytes, name: str) -> Response:
    return Response(result, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


LIMIT = min(MAX_UPLOAD_BYTES, 100 * 1024 * 1024)


@router.get("/convert/targets")
def convert_targets(ext: str, uid: int = Depends(require_user)):
    ext = ext.lower().lstrip(".")
    return {"targets": targets(ext), "kind": kind_of(ext), "limit_mb": LIMIT // (1024 * 1024),
            "needs_office": not office_installed() and ext in OFFICE - {"docx"}}


@router.post("/convert")
def convert(file: UploadFile = File(...), target: str = Form(...), max_size: int = Form(0), quality: int = Form(0),
            bitrate: int = Form(0), pages: str = Form(""), uid: int = Depends(require_user)):
    name = Path(file.filename or "file")
    ext, to = name.suffix.lower().lstrip("."), target.lower().strip().lstrip(".")
    if not ext.isalnum() or not to.isalnum():
        raise HTTPException(400, "Enter a file type such as pdf or mp3")
    opts = {"max_size": max(0, min(max_size, 10000)), "quality": max(0, min(quality, 100)),
            "bitrate": bitrate if bitrate in (96, 128, 192, 320) else 0, "pages": pages.strip()[:200]}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            result = convert_bytes(read_upload(file, LIMIT), ext, to, Path(tmp), opts)
    except HTTPException:
        raise
    except Problem as error:
        raise HTTPException(400, str(error))
    except Exception:
        logging.exception("Conversion failed")
        raise HTTPException(400, f"Couldn't convert that {ext.upper()} file. It may be damaged.")
    final = "zip" if ext == "pdf" and to == "png" and result[:2] == b"PK" else to
    stem = f"{name.stem} pages" if ext == to == "pdf" else name.stem
    return download(result, f"{stem}.{final}")


@router.post("/convert/combine")
def combine(files: list[UploadFile] = File(...), uid: int = Depends(require_user)):
    if len(files) > 200:
        raise HTTPException(400, "Combine up to 200 files at a time")
    read, total = [], 0
    for item in files:
        data = read_upload(item, LIMIT)
        total += len(data)
        if total > 2 * LIMIT:
            raise HTTPException(413, f"Together those files are over {2 * LIMIT // (1024 * 1024)} MB")
        read.append((item.filename or "file", data))
    try:
        result = combine_pdf(read)
    except Problem as error:
        raise HTTPException(400, str(error))
    return download(result, "combined.pdf")
