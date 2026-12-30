"""Reading files of every kind, and what a query written by a model may do."""

import io
import json
import sys

import duckdb
import pytest

from myriad.files.reading import read, split
from myriad.files.tables import BadQuery, query


@pytest.fixture
def out(tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


def write(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    return path


def make_pdf(path, pages):
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(path))
    for lines in pages:
        for n, line in enumerate(lines):
            canvas.drawString(60, 780 - 18 * n, line)
        canvas.showPage()
    canvas.save()
    return path


def make_picture(lines):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1000, 80 * len(lines) + 60), "white")
    draw = ImageDraw.Draw(image)
    for n, line in enumerate(lines):
        draw.text((50, 30 + 80 * n), line, fill="black", font=ImageFont.load_default(44))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def columns(table):
    return {c["name"]: c for c in table["columns"]}


def test_swedish_csv_from_excel(tmp_path, out):
    text = "Datum;Kategori;Belopp\n2026-11-01;Hyra;-8 500,00 kr\n2026-11-02;Lön;31 200,50 kr\n"
    found = read(write(tmp_path, "Månads budget.csv", text.encode("cp1252")), out)
    table = found["tables"][0]
    assert (table["name"], table["rows"]) == ("månads_budget", 2)
    about = columns(table)
    assert about["Datum"]["type"] == "DATE"
    assert (about["Belopp"]["min"], about["Belopp"]["max"]) == (-8500.0, 31200.5)
    assert about["Kategori"]["common"] == ["Hyra", "Lön"]


def test_a_number_that_can_mean_two_things_stays_text(tmp_path, out):
    found = read(write(tmp_path, "a.csv", 'name,price\na,"1,500"\nb,"2,750"\n'), out)
    assert columns(found["tables"][0])["price"]["type"] == "VARCHAR"


def test_excel_with_a_title_and_two_sheets(tmp_path, out):
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Budget 2027"
    for row in (["Household budget"], [], ["Item", "Cost", "Paid"], ["Rent", 9000, None],
                ["Food", 4200.5, None], ["Power", 900, "yes"]):  # fmt: skip
        sheet.append(row)
    book.create_sheet("Empty")
    book.create_sheet("Notes").append(["Ask the bank about the loan"])
    book.save(tmp_path / "b.xlsx")
    found = read(tmp_path / "b.xlsx", out)
    assert [t["name"] for t in found["tables"]] == ["budget_2027"]
    assert columns(found["tables"][0])["Cost"]["max"] == 9000
    assert [p["text"] for p in found["passages"]] == [
        "Household budget",
        "Ask the bank about the loan",
    ]


def test_json_and_parquet(tmp_path, out):
    rows = [{"day": "2026-01-02", "km": 5.5}, {"day": "2026-01-04", "km": 8}]
    found = read(write(tmp_path, "runs.json", json.dumps(rows)), out)
    assert columns(found["tables"][0])["km"]["average"] == 6.75
    (out / "tables.duckdb").unlink()
    duckdb.sql("SELECT 7 AS a").write_parquet(str(tmp_path / "p.parquet"))
    assert read(tmp_path / "p.parquet", out)["tables"][0]["rows"] == 1


def test_pdf_keeps_page_numbers(tmp_path, out):
    path = make_pdf(tmp_path / "a.pdf", [["The offer is valid for 30 days."], ["Total 42 000 kr"]])
    found = read(path, out)
    assert [(p["place"], p["where"], p["text"]) for p in found["passages"]] == [
        ("page", "1", "The offer is valid for 30 days."),
        ("page", "2", "Total 42 000 kr"),
    ]


@pytest.mark.skipif(sys.platform != "darwin", reason="uses the text reader in macOS")
def test_pictures_and_scanned_pages(tmp_path, out):
    data = make_picture(["Total amount 1250 kr", "Due 2027-02-15"])
    found = read(write(tmp_path, "bill.png", data), out)
    assert "1250" in found["passages"][0]["text"] and found["passages"][0]["scanned"]

    from PIL import Image

    Image.open(io.BytesIO(data)).save(tmp_path / "scan.pdf")
    found = read(tmp_path / "scan.pdf", out)
    assert (found["passages"][0]["where"], found["notes"]) == ("1", ["scanned"])
    assert "2027-02-15" in found["passages"][0]["text"]

    empty = read(write(tmp_path, "empty.png", make_picture([""])), out)
    assert empty == {"error": "no_text"}


def test_word_and_markdown_have_sections(tmp_path, out):
    from docx import Document

    document = Document()
    document.add_paragraph("Before")
    document.add_heading("Costs", 1)
    document.add_paragraph("The kiln costs 18 000 kr.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Clay", "900 kr"
    document.save(tmp_path / "a.docx")
    found = read(tmp_path / "a.docx", out)["passages"]
    assert [p["where"] for p in found] == ["", "Costs"]
    assert "Clay | 900 kr" in found[1]["text"]

    text = "intro\n# One\nfirst\n```\n# not a heading\n```\n## Two\nsecond\n"
    found = read(write(tmp_path, "a.md", text), out)["passages"]
    assert [p["where"] for p in found] == ["", "One", "Two"]


def test_broken_and_empty_files_have_a_reason(tmp_path, out):
    assert read(write(tmp_path, "a.pdf", b"not a pdf"), out)["error"] == "file_broken"
    assert read(write(tmp_path, "a.xlsx", b"PK\3\4 nope"), out)["error"] == "file_broken"
    assert read(write(tmp_path, "a.csv", b""), out)["error"] == "file_empty"
    assert read(write(tmp_path, "a.txt", b" \n "), out)["error"] == "file_empty"


def test_long_text_is_split_without_losing_any():
    text = "\n".join(f"Sentence number {n} is here." for n in range(500))
    parts = split(text)
    assert all(len(p) <= 3000 for p in parts)
    assert "\n".join(parts) == text


@pytest.fixture
def tables(tmp_path, out):
    read(write(tmp_path, "budget.csv", "category,amount\nfood,100\nrent,900\nfood,50\n"), out)
    return {"budget": (out / "tables.duckdb", "budget")}


def test_a_query_can_calculate(tables):
    sql = "WITH f AS (SELECT * FROM budget WHERE category = 'food') SELECT sum(amount) AS s FROM f"
    assert query(tables, sql) == (["s"], [(150,)])


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE budget",
        "DELETE FROM file_0.main.budget",
        "SELECT 1; SELECT 2",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM '/etc/passwd'",
        "SELECT content FROM read_text('/etc/hosts')",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM duckdb_databases",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM file_0.main.budget",
        "SELECT (SELECT max(path) FROM duckdb_databases()) FROM budget",
        "WITH x AS (SELECT * FROM glob('/*')) SELECT * FROM x",
        "ATTACH '/tmp/x.db'",
        "COPY budget TO '/tmp/x.csv'",
        "INSTALL httpfs",
        "SET enable_external_access = true",
        "PRAGMA database_list",
        "SHOW TABLES",
        "CREATE TABLE x AS SELECT 1",
        "nonsense",
    ],
)
def test_a_query_cannot_do_anything_else(tables, sql):
    with pytest.raises(BadQuery):
        query(tables, sql)
    assert query(tables, "SELECT count(*) FROM budget")[1] == [(3,)]


def test_a_query_has_limits(tables, monkeypatch):
    monkeypatch.setattr("myriad.files.tables.QUERY_SECONDS", 0.3)
    many = ", ".join(f"range(100000) t{n}" for n in range(4))
    with pytest.raises(BadQuery):
        query(tables, f"SELECT count(*) FROM {many}")
    crossed = " CROSS JOIN ".join(f"budget b{n}" for n in range(24))
    with pytest.raises(BadQuery, match="too long"):
        query(tables, f"SELECT sum(b0.amount * random()) FROM {crossed}")
    with pytest.raises(BadQuery, match="rows"):
        query(tables, "SELECT b.* FROM budget b, budget c, budget d, budget e, budget f")
