"""Saving a plan as Markdown and PDF."""

import os
import stat

import pypdfium2
import pytest

from myriad.export import Document, save
from myriad.export.markdown import markdown
from myriad.export.pdf import pdf
from myriad.models import ModelError

PLAN = Document(
    title="Måla om köket",
    footer="Gjord med Myriad.",
    blocks=[
        {"kind": "text", "text": "Dina ord", "quiet": True},
        {"kind": "heading", "level": 2, "text": "Målet är genomförbart."},
        {"kind": "list", "items": ["Räcker *precis*", "2. Se https://example.com/a_b."]},
        {"kind": "heading", "level": 3, "text": "1. Köp färg"},
        {"kind": "rows", "rows": [["Tid", "1 till 9 dygn"], ["Kostnad", "1 000 kr\nUppskattning"]]},
    ],
)


def words(content: bytes) -> str:
    with pypdfium2.PdfDocument(content) as file:
        return "\n".join(page.get_textpage().get_text_bounded() for page in file)


def test_markdown_keeps_signs_as_signs():
    text = markdown(PLAN)
    assert text.startswith("# Måla om köket\n\n*Dina ord*\n\n## Målet är genomförbart.")
    assert r"- Räcker \*precis\*" in text
    assert r"- 2\. Se <https://example.com/a_b>." in text
    assert "### 1. Köp färg" in text
    assert "- **Kostnad:** 1 000 kr\n  <br>Uppskattning" in text


@pytest.mark.parametrize("text", ["<script>x</script>", "a & b < c", "- not a list", "# no title"])
def test_text_cannot_change_the_file(text):
    document = Document(title="T", footer="F", blocks=[{"kind": "text", "text": text}])
    line = markdown(document).split("\n\n")[1]
    assert line.startswith("\\") or "\\<" in line
    assert text.split()[-1] in words(pdf(document))


def test_a_pdf_has_swedish_letters_and_page_numbers():
    text = words(pdf(PLAN))
    for part in ("Måla om köket", "Målet är genomförbart.", "1 till 9 dygn", "Uppskattning"):
        assert part in text
    long = PLAN.model_copy(update={"blocks": PLAN.blocks * 40})
    with pypdfium2.PdfDocument(pdf(long)) as file:
        assert len(file) > 5


def test_a_very_long_row_and_unknown_signs_do_not_stop_it():
    rows = [["Namn", "ord " * 4000], ["😀 glad", "中"]]
    content = pdf(Document(title="T 😀", footer="F", blocks=[{"kind": "rows", "rows": rows}]))
    assert "glad" in words(content)


@pytest.mark.parametrize("space", ["\u00a0", "\u202f"])
def test_amounts_are_not_split_between_lines(space):
    amount = f"22{space}000{space}kr"
    blocks = [{"kind": "text", "text": f"{'x' * n} {amount} slut"} for n in range(60, 100)]
    text = words(pdf(Document(title="T", footer="F", blocks=blocks)))
    assert text.replace("\u202f", " ").replace("\u00a0", " ").count("22 000 kr") == 40


def test_the_file_is_whole_or_untouched(tmp_path, monkeypatch):
    path = tmp_path / "plan.md"
    path.write_text("old")
    monkeypatch.setattr(os, "replace", lambda *_: (_ for _ in ()).throw(PermissionError("open")))
    with pytest.raises(ModelError) as error:
        save(PLAN, path, "md")
    assert (error.value.code, error.value.detail) == ("export_failed", "")
    assert path.read_text() == "old" and [f.name for f in tmp_path.iterdir()] == ["plan.md"]
    monkeypatch.undo()
    assert save(PLAN, path, "md") == path and path.read_text().startswith("# Måla")


def test_only_the_chosen_kind_is_written(tmp_path):
    assert save(PLAN, tmp_path / "plan.command", "pdf").name == "plan.command.pdf"
    (tmp_path / "plan.md").write_text("mine")
    with pytest.raises(ModelError):
        save(PLAN, tmp_path / "plan", "md")
    assert (tmp_path / "plan.md").read_text() == "mine"
    with pytest.raises(ModelError):
        save(PLAN, tmp_path / "missing" / "plan.md", "md")
    with pytest.raises(ModelError):
        save(PLAN, tmp_path.relative_to("/") / "plan.md", "md")
    made = save(PLAN, tmp_path / "other.pdf", "pdf")
    (tmp_path / "usual").touch()
    assert made.stat().st_mode == (tmp_path / "usual").stat().st_mode
    made.chmod(0o600)
    assert stat.S_IMODE(save(PLAN, made, "pdf").stat().st_mode) == 0o600
