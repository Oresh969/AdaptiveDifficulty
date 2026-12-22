"""Резервная сборка пояснительной записки DOCX из docs/report_source.md.

Использует только python-docx и Pillow из bundled-окружения DSH.
Поддерживает используемую в report_source.md разметку: заголовки, абзацы,
жирный текст, код, маркированные и нумерованные пункты, таблицы и рисунки.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image


DOCS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = DOCS_DIR.parent
SOURCE_PATH = DOCS_DIR / "report_source.md"
OUTPUT_PATH = DOCS_DIR / "Пояснительная_записка.docx"

FONT = "Times New Roman"
CODE_FONT = "Consolas"
TEXT_WIDTH_CM = 17.5
BLACK = RGBColor(0, 0, 0)


def set_run_font(run, name: str = FONT, size: float | None = None, bold: bool | None = None,
                 italic: bool | None = None, color: RGBColor | None = None) -> None:
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = color


def set_style_font(style, name: str, size: float, bold: bool = False, italic: bool = False,
                   color: RGBColor = BLACK) -> None:
    style.font.name = name
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.italic = italic
    style.font.color.rgb = color
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)


def configure_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    set_style_font(normal, FONT, 14)
    pf = normal.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    pf.first_line_indent = Cm(1.25)
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.widow_control = True

    for name, size, align, before, after in (
        ("Heading 1", 16, WD_ALIGN_PARAGRAPH.CENTER, 0, 12),
        ("Heading 2", 14, WD_ALIGN_PARAGRAPH.LEFT, 12, 6),
        ("Heading 3", 14, WD_ALIGN_PARAGRAPH.LEFT, 10, 4),
    ):
        style = doc.styles[name]
        set_style_font(style, FONT, size, bold=True)
        style.paragraph_format.alignment = align
        style.paragraph_format.first_line_indent = Cm(0)
        style.paragraph_format.line_spacing = 1.5
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.page_break_before = False


def add_page_field(paragraph) -> None:
    run = paragraph.add_run()
    set_run_font(run, FONT, 12)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "2"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for element in (begin, instr, separate, text, end):
        run._r.append(element)


def setup_section(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(1.0)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.footer_distance = Cm(1.0)
    section.different_first_page_header_footer = True
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    add_page_field(p)


def centered_line(doc: Document, text: str, size: float = 14, bold: bool = False,
                  before: float = 0, after: float = 0, italic: bool = False) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(after)
    p.paragraph_format.line_spacing = 1.15
    run = p.add_run(text)
    set_run_font(run, FONT, size, bold=bold, italic=italic)


def add_title_page(doc: Document) -> None:
    centered_line(doc, "[НАИМЕНОВАНИЕ УЧЕБНОГО ЗАВЕДЕНИЯ]", 14, True, before=0, after=4)
    centered_line(doc, "[Факультет / институт, кафедра]", 13, False, after=70)
    centered_line(doc, "КУРСОВАЯ РАБОТА", 18, True, after=8)
    centered_line(doc, "по дисциплине «Искусственный интеллект»", 14, False, after=4)
    centered_line(doc, "по теме:", 14, False, after=10)
    centered_line(
        doc,
        "«Разработка модели машинного обучения для адаптивного управления "
        "уровнем сложности компьютерной игры»",
        17,
        True,
        after=85,
    )
    for line in (
        "Выполнил(а): [ФИО студента]",
        "Группа: [номер группы]",
        "Руководитель: [должность, учёная степень, ФИО]",
        "Оценка: __________________",
    ):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.left_indent = Cm(8.0)
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.line_spacing = 1.3
        p.paragraph_format.space_after = Pt(8)
        run = p.add_run(line)
        set_run_font(run, FONT, 14)
    centered_line(doc, "[Город], 2026", 14, False, before=95, after=0)
    doc.add_page_break()


def parse_blocks(text: str) -> list[tuple]:
    lines = text.splitlines()
    start = 0
    for index, line in enumerate(lines):
        if line.startswith("## "):
            start = index
            break
    blocks: list[tuple] = []
    i = start
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        if not line:
            i += 1
            continue
        if line.startswith("<!--"):
            i += 1
            continue
        if line.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i].rstrip("\r\n"))
                i += 1
            i += 1
            blocks.append(("code", "\n".join(code_lines)))
        elif line.startswith("#### "):
            blocks.append(("h3", line[5:].strip()))
            i += 1
        elif line.startswith("### "):
            blocks.append(("h2", line[4:].strip()))
            i += 1
        elif line.startswith("## "):
            blocks.append(("h1", line[3:].strip()))
            i += 1
        elif line.startswith("# "):
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells):
                    rows.append(cells)
                i += 1
            blocks.append(("table", rows))
        elif line.startswith("![") and "](" in line:
            match = re.match(r"!\[(.+?)\]\((.+?)\)", line)
            if match:
                blocks.append(("image", match.group(1), match.group(2)))
            i += 1
        elif line.startswith("**Таблица") and line.endswith("**"):
            blocks.append(("table_caption", line.strip("*")))
            i += 1
        elif line.startswith("- ") or line.startswith("* "):
            blocks.append(("bullet", line[2:].strip()))
            i += 1
        elif re.match(r"^\d+[\).]\s+", line):
            blocks.append(("numbered", line))
            i += 1
        elif line in ("---", "***", "___"):
            i += 1
        else:
            blocks.append(("p", line))
            i += 1
    return blocks


TOKEN_RE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)")


def add_inline(paragraph, text: str, size: float = 14, base_bold: bool = False,
               code_size: float | None = None, break_code_underscores: bool = False) -> None:
    for part in TOKEN_RE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            set_run_font(run, FONT, size, bold=True, color=BLACK)
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            code_text = part[1:-1]
            if break_code_underscores:
                # Даём оформителю возможность перенести длинный идентификатор после «_».
                code_text = code_text.replace("_", "_\u200b")
            run = paragraph.add_run(code_text)
            effective_code_size = code_size if code_size is not None else max(size - 1.8, 7.1)
            set_run_font(run, CODE_FONT, effective_code_size, bold=base_bold, color=RGBColor(0x1F, 0x3A, 0x5F))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            set_run_font(run, FONT, size, bold=base_bold, italic=True, color=BLACK)
        else:
            run = paragraph.add_run(part)
            set_run_font(run, FONT, size, bold=base_bold, color=BLACK)


def shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_repeat_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def add_table(doc: Document, rows: list[list[str]]) -> None:
    if not rows:
        return
    columns = max(len(r) for r in rows)
    font_size = 11.0 if columns <= 4 else (10.0 if columns == 5 else 9.0)
    table = doc.add_table(rows=len(rows), cols=columns)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    # Для отдельных таблиц с длинными заголовками/формулами задаём ширины столбцов вручную.
    manual_widths: dict[str, list[float]] = {
        "Ситуация": [3.8, 1.63, 1.63, 1.50, 1.63, 1.63, 2.55, 2.55],
        "Набор проверок": [4.6, 5.8, 3.3, 3.3],
    }
    widths = manual_widths.get(rows[0][0])
    if widths and len(widths) == columns:
        table.autofit = False
        for idx, width in enumerate(widths):
            table.columns[idx].width = Cm(width)
    for r_idx, row_data in enumerate(rows):
        for c_idx in range(columns):
            text = row_data[c_idx] if c_idx < len(row_data) else ""
            cell = table.cell(r_idx, c_idx)
            if widths and len(widths) == columns:
                cell.width = Cm(widths[c_idx])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if r_idx == 0 or c_idx > 0 else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.line_spacing = 1.0
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(1.5)
            add_inline(
                p, text, font_size, base_bold=(r_idx == 0),
                code_size=(6.0 if font_size <= 9.0 else None),
                break_code_underscores=(r_idx == 0),
            )
            if r_idx == 0:
                shade_cell(cell, "DCE6F1")
    # Не допускаем разрыв одной строки таблицы между страницами.
    for row in table.rows:
        tr_pr = row._tr.get_or_add_trPr()
        cant_split = OxmlElement("w:cantSplit")
        cant_split.set(qn("w:val"), "true")
        tr_pr.append(cant_split)
    set_repeat_header(table.rows[0])
    # Небольшие таблицы стараемся целиком удерживать на одной странице.
    if len(table.rows) <= 9:
        for row in table.rows[:-1]:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True
    spacer = doc.add_paragraph()
    spacer.paragraph_format.first_line_indent = Cm(0)
    spacer.paragraph_format.line_spacing = 1.0
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(0)
    r = spacer.add_run("")
    set_run_font(r, FONT, 6)


def add_image(doc: Document, caption: str, rel_path: str) -> None:
    image_path = (DOCS_DIR / rel_path).resolve()
    if not image_path.exists():
        raise FileNotFoundError(image_path)
    with Image.open(image_path) as img:
        w, h = img.size
    if "confusion_matrix" in image_path.name:
        width = Cm(12.4)
    elif "architecture" in image_path.name or "adaptation_dynamics" in image_path.name:
        width = Cm(16.6)
    elif "class_profiles" in image_path.name or "feature_importance" in image_path.name:
        width = Cm(16.2)
    else:
        width = Cm(16.2)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0
    run = p.add_run()
    run.add_picture(str(image_path), width=width)
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.first_line_indent = Cm(0)
    cap.paragraph_format.space_before = Pt(0)
    cap.paragraph_format.space_after = Pt(10)
    cap.paragraph_format.line_spacing = 1.15
    cap.paragraph_format.keep_with_next = False
    run = cap.add_run(caption)
    set_run_font(run, FONT, 12, color=BLACK)


def build(toc_pages: dict[str, int] | None = None) -> Document:
    text = SOURCE_PATH.read_text(encoding="utf-8")
    blocks = parse_blocks(text)
    doc = Document()
    setup_section(doc)
    configure_styles(doc)
    props = doc.core_properties
    props.title = "Разработка модели машинного обучения для адаптивного управления уровнем сложности компьютерной игры"
    props.subject = "Пояснительная записка к курсовой работе"
    props.author = "[ФИО студента]"
    props.keywords = "машинное обучение, Random Forest, адаптивная сложность, Godot, Python"
    props.comments = "Собрано из docs/report_source.md скриптом docs/build_report_lead.py"

    add_title_page(doc)

    # Содержание: заголовки верхних уровней и номера страниц (при наличии карты из PDF-прохода).
    toc_heading = doc.add_paragraph()
    toc_heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    toc_heading.paragraph_format.first_line_indent = Cm(0)
    toc_heading.paragraph_format.space_after = Pt(12)
    run = toc_heading.add_run("СОДЕРЖАНИЕ")
    set_run_font(run, FONT, 16, bold=True)
    for kind, value in [(b[0], b[1]) for b in blocks if b[0] in ("h1", "h2")]:
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.left_indent = Cm(0 if kind == "h1" else 0.75)
        p.paragraph_format.line_spacing = 1.15
        p.paragraph_format.space_before = Pt(2 if kind == "h2" else 5)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.tab_stops.add_tab_stop(Cm(TEXT_WIDTH_CM), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        title = re.sub(r"\*\*|`", "", value)
        page_number = str((toc_pages or {}).get(value, "—"))
        run = p.add_run(title + "\t" + page_number)
        set_run_font(run, FONT, 13 if kind == "h2" else 14, bold=(kind == "h1"))

    first_h1 = True
    pending_table_caption: str | None = None
    for block in blocks:
        kind = block[0]
        if kind == "h1":
            p = doc.add_paragraph(style="Heading 1")
            p.paragraph_format.page_break_before = True
            run = p.add_run(block[1])
            set_run_font(run, FONT, 16, bold=True, color=BLACK)
            first_h1 = False
            pending_table_caption = None
        elif kind == "h2":
            p = doc.add_paragraph(style="Heading 2")
            run = p.add_run(block[1])
            set_run_font(run, FONT, 14, bold=True, color=BLACK)
        elif kind == "h3":
            p = doc.add_paragraph(style="Heading 3")
            run = p.add_run(block[1])
            set_run_font(run, FONT, 14, bold=True, italic=True, color=BLACK)
        elif kind == "p":
            p = doc.add_paragraph()
            add_inline(p, block[1])
        elif kind == "table_caption":
            pending_table_caption = block[1]
            p = doc.add_paragraph()
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.15
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            run = p.add_run(block[1])
            set_run_font(run, FONT, 12.5, bold=True)
        elif kind == "table":
            add_table(doc, block[1])
            pending_table_caption = None
        elif kind == "image":
            add_image(doc, block[1], block[2])
        elif kind == "code":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.first_line_indent = Cm(0)
            p.paragraph_format.left_indent = Cm(0.45)
            p.paragraph_format.line_spacing = 1.0
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(8)
            p.paragraph_format.keep_together = True
            p_pr = p._p.get_or_add_pPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), "F3F5F7")
            p_pr.append(shd)
            code_lines = block[1].split("\n")
            run = p.add_run()
            set_run_font(run, CODE_FONT, 9.5, color=RGBColor(0x1F, 0x2D, 0x3D))
            for idx, code_line in enumerate(code_lines):
                parts = code_line.split("\t")
                for j, part in enumerate(parts):
                    if part:
                        run.add_text(part)
                    if j < len(parts) - 1:
                        run.add_text("\t")
                if idx < len(code_lines) - 1:
                    run.add_break()
        elif kind == "bullet":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(1.25)
            p.paragraph_format.first_line_indent = Cm(-0.55)
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            run = p.add_run("•  ")
            set_run_font(run, FONT, 14)
            add_inline(p, block[1])
        elif kind == "numbered":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(1.25)
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            add_inline(p, block[1])
    return doc


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--toc-pages", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()
    pages_path = args.toc_pages
    if pages_path is None and (DOCS_DIR / "toc_pages.json").exists():
        pages_path = DOCS_DIR / "toc_pages.json"
    pages = json.loads(pages_path.read_text(encoding="utf-8")) if pages_path else None
    doc = build(pages)
    doc.save(args.output)
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()
