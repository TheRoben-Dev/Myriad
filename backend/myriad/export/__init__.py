"""Saves a plan as a file. The interface decides what it says, in the user's language, and this only
decides how it looks."""

import contextlib
import logging
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from ..models import ModelError

log = logging.getLogger("myriad.export")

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
        raise ModelError("export_failed")
    # Never another kind of file than the user chose, such as one that the system runs.
    if path.suffix.lower() != f".{kind}":
        path = path.with_name(f"{path.name}.{kind}")
        if path.exists():  # the save window asked about another name
            raise ModelError("export_failed")
    content = pdf(document) if kind == "pdf" else markdown(document).encode()
    # Made like any other new file, so it gets the rights that the user's files usually have.
    draft = path.with_name(f".myriad-{secrets.token_hex(6)}")
    try:
        with draft.open("xb") as file:
            file.write(content)
        if path.exists():
            shutil.copymode(path, draft)
        os.replace(draft, path)
    except OSError as error:
        with contextlib.suppress(OSError):
            draft.unlink()
        log.warning("A plan could not be saved: %s", error.strerror or type(error).__name__)
        raise ModelError("export_failed") from error
    return path
