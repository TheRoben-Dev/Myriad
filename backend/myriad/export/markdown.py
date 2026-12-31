"""A plan as Markdown that reads the same in every program."""

import re

from . import Document, Heading, Items, Paragraph

URL = re.compile(r"https?://[^\s<>()]+[^\s<>().,;:]")


def _plain(text: str) -> str:
    """Signs that Markdown gives a meaning are kept as signs. Addresses stay links."""
    text = " ".join(text.split())
    parts, end = [], 0
    for found in URL.finditer(text):
        parts += [_escape(text[end : found.start()]), f"<{found[0]}>"]
        end = found.end()
    escaped = "".join([*parts, _escape(text[end:])])
    # At the start of a line these would begin a list, a heading or a line across.
    return re.sub(
        r"^(\d+)([.)])(?=\s)|^(?=[-+#=~])", lambda m: f"{m[1]}\\{m[2]}" if m[1] else "\\", escaped
    )


def _escape(text: str) -> str:
    return re.sub(r"([\\`*_\[\]<>|&])", r"\\\1", text)


def markdown(document: Document) -> str:
    parts = [f"# {_plain(document.title)}"]
    for block in document.blocks:
        if isinstance(block, Heading):
            parts.append(f"{'#' * block.level} {_plain(block.text)}")
        elif isinstance(block, Paragraph):
            parts.append(f"*{_plain(block.text)}*" if block.quiet else _plain(block.text))
        elif isinstance(block, Items):
            parts.append("\n".join(f"- {_plain(text)}" for text in block.items))
        else:
            lines = []
            for name, value in block.rows:
                first, *rest = [_plain(line) for line in value.splitlines() if line.strip()] or [""]
                lines.append(f"- **{_plain(name)}:** {first}")
                lines += [f"  <br>{line}" for line in rest]
            parts.append("\n".join(lines))
    return "\n\n".join([*parts, "---", _plain(document.footer)]) + "\n"
