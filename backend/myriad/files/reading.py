"""Turns one file into passages of text or tables. Runs in a process of its own.

A broken or hostile file can then neither crash Myriad nor keep it busy forever. The result is
written to a folder: content.json, and tables.duckdb if there are tables.
"""

import csv
import io
import json
import re
import signal
import sys
from datetime import date, datetime
from pathlib import Path

from ..config.files import OCR_PAGES_MAX, PASSAGE_SIZE, READ_SECONDS, SHEETS_MAX, TEXT_MAX
from .ocr import NoReader, read_image
from .tables import literal, load, table_name

KINDS = {
    **dict.fromkeys((".csv", ".tsv", ".xlsx", ".json", ".parquet"), "tables"),
    **dict.fromkeys((".pdf", ".docx", ".txt", ".md", ".markdown"), "document"),
    **dict.fromkeys((".png", ".jpg", ".jpeg"), "image"),
}


class Unreadable(Exception):
    """The text is a code that the interface translates."""


class Content:
    def __init__(self, kind: str):
        self.kind, self.passages, self.tables, self.notes = kind, [], [], []
        self.size = 0
        self.about: dict[str, str] = {}  # for web pages

    def add(self, place: str, where, text: str, *, scanned: bool = False) -> None:
        """`place` and `where` say where the text is, such as page 3."""
        text = re.sub(r"\n{3,}", "\n\n", text.replace("\0", "").replace("\r\n", "\n")).strip()
        for part in split(text):
            if self.size + len(part) > TEXT_MAX:
                self.note("cut")
                return
            self.size += len(part)
            self.passages.append(
                {"place": place, "where": str(where), "text": part, "scanned": scanned}
            )

    def note(self, code: str) -> None:
        if code not in self.notes:
            self.notes.append(code)


def split(text: str) -> list[str]:
    """Pieces of a limited size, cut between paragraphs, lines or words if possible."""
    parts = []
    while len(text) > PASSAGE_SIZE:
        cut = next(
            (
                at
                for mark in ("\n\n", "\n", ". ", " ")
                if (at := text.rfind(mark, PASSAGE_SIZE // 2, PASSAGE_SIZE)) > 0
            ),
            PASSAGE_SIZE - 1,
        )
        parts.append(text[: cut + 1].strip())
        text = text[cut + 1 :]
    return [p for p in [*parts, text.strip()] if p]


def decoded(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")  # what Excel writes on Windows


# Tables


def _load_csv(out: Path, name: str, text: str) -> dict:
    copy = out / "table.csv"
    copy.write_text(text, encoding="utf-8")
    try:
        # All rows are read before the types are chosen, so a late odd value cannot break it.
        source = f"read_csv({literal(copy)}, sample_size = -1, null_padding = true)"
        return load(out / "tables.duckdb", name, source)
    finally:
        copy.unlink()


def read_csv(path: Path, out: Path, content: Content) -> None:
    text = decoded(path.read_bytes())
    if not text.strip():
        raise Unreadable("file_empty")
    content.tables.append(_load_csv(out, table_name(path.stem), text))


def read_excel(path: Path, out: Path, content: Content) -> None:
    from openpyxl import load_workbook

    # Formulas are read as the values that Excel saved. Without one, the cell is empty.
    book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    for sheet in book.worksheets[:SHEETS_MAX]:
        rows = ([_cell(v) for v in row] for row in sheet.iter_rows(values_only=True))
        rows = [r for r in rows if any(v != "" for v in r)]
        if not rows:
            continue
        # A title above the table is skipped: the header is the first row that is nearly full.
        width = max(sum(v != "" for v in r) for r in rows[:50])
        start = next(i for i, r in enumerate(rows) if sum(v != "" for v in r) >= 0.7 * width)
        if start:
            title = "\n".join(" ".join(filter(None, r)) for r in rows[:start])
            content.add("sheet", sheet.title, title)
        if len(rows) - start < 2:
            content.add("sheet", sheet.title, "\n".join(" ".join(r) for r in rows[start:]))
            continue
        text = io.StringIO()
        csv.writer(text).writerows(rows[start:])
        taken = {t["name"] for t in content.tables}
        content.tables.append(_load_csv(out, table_name(sheet.title, taken), text.getvalue()))
    if len(book.worksheets) > SHEETS_MAX:
        content.note("cut")


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        value = value.date()
    return value.isoformat() if isinstance(value, date) else str(value)


def read_json(path: Path, out: Path, content: Content) -> None:
    text = decoded(path.read_bytes())
    copy = out / "table.json"
    copy.write_text(text, encoding="utf-8")
    try:
        source = f"read_json_auto({literal(copy)})"
        content.tables.append(load(out / "tables.duckdb", table_name(path.stem), source))
    finally:
        copy.unlink()


def read_parquet(path: Path, out: Path, content: Content) -> None:
    source = f"read_parquet({literal(path)})"
    content.tables.append(load(out / "tables.duckdb", table_name(path.stem), source))


# Documents


def read_pdf(path: Path, _: Path, content: Content) -> None:
    import pypdfium2

    try:
        document = pypdfium2.PdfDocument(path)
    except pypdfium2.PdfiumError as error:
        raise Unreadable("file_locked" if "assword" in str(error) else "file_broken") from error
    scanned = 0
    for number, page in enumerate(document, 1):
        text = page.get_textpage().get_text_bounded()
        # 3 is an image. A page with one and next to no text has been scanned.
        pictures = any(o.type == 3 for o in page.get_objects(max_depth=3))
        if len(text.strip()) >= 20 or not pictures:
            content.add("page", number, text)
            continue
        scanned += 1
        if scanned > OCR_PAGES_MAX:
            content.note("cut")
            break
        picture = io.BytesIO()
        page.render(scale=200 / 72).to_pil().convert("RGB").save(picture, "PNG")
        content.add("page", number, _ocr(picture.getvalue()), scanned=True)
    if scanned:
        content.note("scanned")


def _ocr(data: bytes) -> str:
    try:
        return read_image(data)
    except NoReader as error:
        raise Unreadable("no_image_reader") from error


def read_word(path: Path, _: Path, content: Content) -> None:
    from docx import Document
    from docx.table import Table

    section, lines = "", []

    def close() -> None:
        content.add("section", section, "\n".join(lines))
        lines.clear()

    for block in Document(str(path)).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                lines.append(" | ".join(" ".join(c.text.split()) for c in row.cells))
        elif (block.style.name or "").startswith(("Heading", "Title")) and block.text.strip():
            close()
            section = block.text.strip()[:120]
            lines.append(section)
        else:
            lines.append(block.text)
    close()


def read_text(path: Path, _: Path, content: Content) -> None:
    text = decoded(path.read_bytes())
    if path.suffix.lower() == ".txt":
        content.add("text", "", text)
        return
    add_markdown(text, content)


def add_markdown(text: str, content: Content) -> None:
    """Each heading starts a section. Not inside a code block."""
    section, lines, code = "", [], False
    for line in text.splitlines():
        if line.startswith("```"):
            code = not code
        if not code and (heading := re.match(r"#{1,6}\s+(.+)", line)):
            content.add("section", section, "\n".join(lines))
            section, lines = heading[1].strip()[:120], []
        lines.append(line)
    content.add("section", section, "\n".join(lines))


def read_page(path: Path, _: Path, content: Content) -> None:
    """The main text of a web page, without menus, advertising and text that is not shown."""
    import trafilatura
    from lxml import html

    page = trafilatura.load_html(path.read_bytes())
    if page is None:
        raise Unreadable("file_empty")
    for hidden in page.xpath(
        "//*[@hidden or @aria-hidden='true' or contains(translate(@style, ' ', ''), 'display:none')"
        " or contains(translate(@style, ' ', ''), 'visibility:hidden')]"
    ):
        if hidden.getparent() is not None:
            hidden.drop_tree()
    source = html.tostring(page, encoding="unicode")
    about = trafilatura.extract_metadata(source, extensive=False)
    published = about.date if about else None
    if published and published <= date.today().isoformat():
        content.about["published"] = published
    if about and about.title:
        content.about["title"] = " ".join(about.title.split())
    text = trafilatura.extract(
        source, output_format="markdown", include_comments=False, include_tables=True,
        include_formatting=True, favor_recall=True,
    )  # fmt: skip
    # Marks for bold text would keep a quote from matching what the page says.
    add_markdown(re.sub(r"\*\*|__", "", text or ""), content)


def read_picture(path: Path, _: Path, content: Content) -> None:
    from PIL import Image

    with Image.open(path) as image:
        image.load()
    content.add("image", "", _ocr(path.read_bytes()), scanned=True)
    content.note("scanned")


READERS = {
    ".csv": read_csv, ".tsv": read_csv, ".xlsx": read_excel, ".json": read_json,
    ".parquet": read_parquet, ".pdf": read_pdf, ".docx": read_word, ".txt": read_text,
    ".md": read_text, ".markdown": read_text, ".png": read_picture, ".jpg": read_picture,
    ".jpeg": read_picture, ".html": read_page,
}  # fmt: skip


def read(path: Path, out: Path) -> dict:
    kind = path.suffix.lower()
    content = Content(KINDS.get(kind, "document"))  # web pages are only read by Myriad itself
    try:
        READERS[kind](path, out, content)
    except Unreadable as error:
        return {"error": str(error)}
    except Exception as error:  # noqa: BLE001 - files can be broken in any way
        return {"error": "file_broken", "detail": type(error).__name__}
    if not content.passages and not content.tables:
        return {"error": "no_text" if "scanned" in content.notes else "file_empty"}
    return {
        "kind": content.kind,
        "passages": content.passages,
        "tables": content.tables,
        "notes": content.notes,
        "about": content.about,
    }


def main(arguments: list[str]) -> int:
    if hasattr(signal, "alarm"):
        signal.alarm(READ_SECONDS + 5)  # ends this process even if Myriad is gone
    path, out = map(Path, arguments)
    (out / "content.json").write_text(json.dumps(read(path, out)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
