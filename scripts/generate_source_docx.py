"""从当前产品源码生成分页文本、文件清单和 Word 源码对照稿。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import sys

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor

if __package__:
    from . import count_source_lines as materials
else:
    import count_source_lines as materials


OUTPUT_DIR = (
    Path(__file__).resolve().parents[1]
    / "docs/software-copyright/current-draft-2026-10-19/source-code"
)
OUTPUT_DOCX = OUTPUT_DIR / "yunxun-project-source-code-current.docx"

# 与原 docx 保持一致的几何量（EMU）
PAGE_WIDTH = Emu(7560310)
PAGE_HEIGHT = Emu(10692130)
MARGIN_TOP_BOTTOM = Emu(411480)
MARGIN_LEFT_RIGHT = Emu(502920)

HEADER_FONT = "宋体"
HEADER_SIZE = Pt(10.5)
CODE_FONT = "Consolas"
CODE_EAST_ASIA_FONT = "宋体"
CODE_SIZE = Pt(8)
CODE_LINE_SPACING = Pt(9.5)


def set_run_font(run, ascii_font: str, east_asia_font: str, size, bold: bool) -> None:
    run.font.name = ascii_font
    run.font.size = size
    run.font.bold = bold
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    r_fonts.set(qn("w:ascii"), ascii_font)
    r_fonts.set(qn("w:hAnsi"), ascii_font)
    r_fonts.set(qn("w:eastAsia"), east_asia_font)


def add_header_paragraph(doc: Document, text: str, page_break_before: bool) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(3)
    if page_break_before:
        p.paragraph_format.page_break_before = True
    run = p.add_run(text)
    set_run_font(run, HEADER_FONT, HEADER_FONT, HEADER_SIZE, bold=True)


def add_code_paragraph(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    pf.line_spacing = CODE_LINE_SPACING
    run = p.add_run(text)
    set_run_font(run, CODE_FONT, CODE_EAST_ASIA_FONT, CODE_SIZE, bold=False)


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT_DIR
    out_docx = Path(sys.argv[2]) if len(sys.argv) > 2 else (out_dir / OUTPUT_DOCX.name)
    files = materials.collect_source_files()
    statistics = materials.calculate_statistics(files)
    source_path, _ = materials.generate_materials(out_dir, files, statistics)
    pages = source_path.read_text(encoding="utf-8").rstrip("\n").split("\n\f\n")
    paths = (item.relative_path.as_posix() for item in files for _ in item.lines)

    doc = Document()

    # 文档元数据：去掉 python-docx 的模板默认值，避免提交材料露出生成痕迹。
    core = doc.core_properties
    core.title = "云寻智慧农业工作台软件 1.0.0 源代码"
    core.subject = "软件著作权申请源代码材料"
    core.author = "Yangmingyue"
    core.last_modified_by = "Yangmingyue"
    core.comments = ""
    core.keywords = "软件著作权, 源代码"
    generated_at = datetime.now().astimezone()
    core.created = generated_at
    core.modified = generated_at

    # 页面设置
    section = doc.sections[0]
    section.page_width = PAGE_WIDTH
    section.page_height = PAGE_HEIGHT
    section.top_margin = MARGIN_TOP_BOTTOM
    section.bottom_margin = MARGIN_TOP_BOTTOM
    section.left_margin = MARGIN_LEFT_RIGHT
    section.right_margin = MARGIN_LEFT_RIGHT

    # Normal 样式默认字体（代码用）
    normal = doc.styles["Normal"]
    normal.font.name = CODE_FONT
    normal.font.size = CODE_SIZE
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), CODE_EAST_ASIA_FONT)

    heading = doc.styles["Heading 1"]
    heading.font.name = CODE_FONT
    heading.font.size = Pt(10)
    heading.font.bold = True
    heading.font.color.rgb = RGBColor.from_string("243647")
    heading.paragraph_format.space_before = Pt(4)
    heading.paragraph_format.space_after = Pt(2)
    heading.paragraph_format.keep_with_next = True

    continuation = doc.styles.add_style("Continued File", WD_STYLE_TYPE.PARAGRAPH)
    continuation.font.name = CODE_FONT
    continuation.font.size = Pt(8)
    continuation.paragraph_format.space_after = Pt(2)
    continuation.paragraph_format.keep_with_next = True

    previous_path = None
    for page_index, page in enumerate(pages):
        header, *body = page.split("\n")
        add_header_paragraph(doc, header, page_break_before=(page_index > 0))
        for line_index, line in enumerate(body):
            path = next(paths)
            if path != previous_path:
                doc.add_paragraph(path, style=heading)
                previous_path = path
            elif line_index == 0:
                doc.add_paragraph(f"{path}（续）", style=continuation)
            add_code_paragraph(doc, line)

    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_docx)
    print(f"已生成：{out_docx}")
    print(f"页面数：{len(pages)}")
    total_body = sum(len(page.split(chr(10))) - 1 for page in pages)
    print(f"正文行数：{total_body}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
