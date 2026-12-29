"""Lets the Code Copilot chat hand back complete files the user can download."""
import io
import re
import zipfile
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.auth import require_user

router = APIRouter(prefix="/api")


def safe_relative_name(name: str) -> str | None:
    normalized = name.replace("\\", "/").strip()
    path = PurePosixPath(normalized)
    if not normalized or path.is_absolute() or ".." in path.parts or re.match(r"^[A-Za-z]:", normalized):
        return None
    if len(normalized) > 500:
        return None
    return normalized

FILE_RULES = (
    "\n\nFILE DELIVERY: When the user asks you to write, rewrite, fix or change a file, this replaces the "
    "patch format above. Give a short explanation, then each new or changed file COMPLETE, exactly like this, "
    "without code fences:\n=== FILE: path/name.ext ===\n<entire file>\n=== END ===\n"
    "Never put '...' or 'unchanged' in place of code. Only rewrite a file you were shown in full (or that is "
    "new); if you only saw part of it or none, say which file you need. If this conversation already contains a "
    "newer version you wrote, build on that one. For questions, just answer normally."
)


class CodeFile(BaseModel):
    name: str
    content: str


class Files(BaseModel):
    files: list[CodeFile]


@router.post("/files/zip")
def zip_files(body: Files, _uid: int = Depends(require_user)):
    if not body.files or len(body.files) > 50 or sum(len(f.content) for f in body.files) > 2_000_000:
        raise HTTPException(413, "Too many or too large files to zip.")
    out, used = io.BytesIO(), set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in body.files:
            name = safe_relative_name(file.name)
            if name and name not in used:
                used.add(name)
                archive.writestr(name, file.content)
    return Response(out.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="eshu-files.zip"'})
