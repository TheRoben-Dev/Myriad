"""Saves a plan as a file. The interface decides what it says, in the user's language, and this only
decides how it looks."""

import contextlib
import os
import re
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..models import ModelError

Text = Annotated[str, Field(max_length=20_000)]


class Heading(BaseModel):
    kind: Literal["heading"]
    level: Literal[2, 3]
    text: Text


class Paragraph(BaseModel):
    kind: Literal["text"]
    text: Text
    quiet: bool = False


class Items(BaseModel):
    kind: Literal["list"]
    items: list[Text] = Field(max_length=200)


class Rows(BaseModel):
    """A name and what belongs to it. A line break in the second starts a new line."""

    kind: Literal["rows"]
    rows: list[tuple[Text, Text]] = Field(max_length=500)


Block = Annotated[Heading | Paragraph | Items | Rows, Field(discriminator="kind")]
Kind = Literal["pdf", "md"]


class Document(BaseModel):
    title: Text
    footer: Text
    blocks: list[Block] = Field(max_length=2000)


def one_line(text: str) -> str:
    """Keeps hard spaces, which hold `22 000 kr` together."""
    return re.sub(r"[ \t\r\n]+", " ", text).strip()


def save(document: Document, path: Path, kind: Kind) -> Path:
    """Writes the whole file or nothing, so an older file is never left half replaced."""
    from .markdown import markdown
    from .pdf import pdf

    if not path.is_absolute():
        raise ModelError("export_failed", "not a full path")
    # Never another kind of file than the user chose, such as one that the system runs.
    if path.suffix.lower() != f".{kind}":
        path = path.with_name(f"{path.name}.{kind}")
        if path.exists():  # the save window asked about another name
            raise ModelError("export_failed", f"{path.name} exists")
    content = pdf(document) if kind == "pdf" else markdown(document).encode()
    draft = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".myriad-", delete=False) as file:
            draft = file.name
            file.write(content)
        os.replace(draft, path)
    except OSError as error:
        if draft:
            with contextlib.suppress(OSError):
                os.unlink(draft)
        raise ModelError("export_failed", str(error)) from error
    return path
