"""从全量源码材料生成一般交存的前后各 30 页鉴别材料（txt + docx）。

前 30 页：从文件起点累计，截到「不超过 1500 行的最后一个文件边界」（页尾落在文件末行）。
后 30 页：从尾部累计，截到「不少于 1500 行的最后一个文件边界」（页首落在文件首行）。
两段各自按每页 50 行重新分页，页码重编为共 60 页。

用法：
  python scripts/generate_deposit.py [输出目录]
"""

from __future__ import annotations

import sys
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

if __package__:
    from . import count_source_lines as materials
    from . import generate_source_docx as docx_helpers
else:
    import count_source_lines as materials
    import generate_source_docx as docx_helpers

SOFTWARE_FULL_NAME = materials.SOFTWARE_FULL_NAME
SOFTWARE_VERSION = materials.SOFTWARE_VERSION
PAGES_EACH_SIDE = 30
LINES_PER_PAGE = materials.LINES_PER_PAGE


def _paginate(lines: list[str]) -> list[list[str]]:
    return [lines[i:i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)]


def _paginate_to(lines: list[str], page_count: int) -> list[list[str]]:
    """把 lines 均匀铺成恰好 page_count 页（每页 >=50 行，余数分给前几页）。"""
    size, extra = divmod(len(lines), page_count)
    pages: list[list[str]] = []
    start = 0
    for index in range(1, page_count + 1):
        end = index * size + min(index, extra)
        pages.append(lines[start:end])
        start = end
    return pages


def main() -> int:
    output_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else materials.DEFAULT_OUTPUT_DIR
    files = materials.collect_source_files()
    all_lines = [line for source_file in files for line in source_file.lines]
    total = len(all_lines)

    boundaries: list[int] = []
    accumulated = 0
    for source_file in files:
        accumulated += source_file.line_count
        boundaries.append(accumulated)

    target = PAGES_EACH_SIDE * LINES_PER_PAGE  # 1500
    front_end = min(boundaries, key=lambda b: abs(b - target))
    back_candidates = [b for b in boundaries if b > front_end]
    back_start = min(back_candidates, key=lambda b: abs((total - b) - target))

    front_pages = _paginate_to(all_lines[:front_end], PAGES_EACH_SIDE)
    back_pages = _paginate_to(all_lines[back_start:], PAGES_EACH_SIDE)
    pages = front_pages + back_pages
    page_count = len(pages)

    rendered: list[str] = []
    for index, body in enumerate(pages, start=1):
        header = f"{SOFTWARE_FULL_NAME} {SOFTWARE_VERSION}    第 {index} 页 / 共 {page_count} 页"
        rendered.append("\n".join((header, *body)))

    output_dir.mkdir(parents=True, exist_ok=True)
    txt_path = output_dir / "source-code-deposit-60p.txt"
    txt_path.write_text("\n\f\n".join(rendered) + "\n", encoding="utf-8", newline="\n")

    # docx
    doc = Document()
    section = doc.sections[0]
    section.page_width = docx_helpers.PAGE_WIDTH
    section.page_height = docx_helpers.PAGE_HEIGHT
    section.top_margin = docx_helpers.MARGIN_TOP_BOTTOM
    section.bottom_margin = docx_helpers.MARGIN_TOP_BOTTOM
    section.left_margin = docx_helpers.MARGIN_LEFT_RIGHT
    section.right_margin = docx_helpers.MARGIN_LEFT_RIGHT
    normal = doc.styles["Normal"]
    normal.font.name = docx_helpers.CODE_FONT
    normal.font.size = docx_helpers.CODE_SIZE
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), docx_helpers.CODE_EAST_ASIA_FONT)
    core = doc.core_properties
    core.title = f"{SOFTWARE_FULL_NAME} {SOFTWARE_VERSION} 源代码鉴别材料"
    core.subject = "软件著作权申请源代码材料"
    core.author = "Yangmingyue"
    core.last_modified_by = "Yangmingyue"
    core.comments = ""
    core.keywords = "软件著作权, 源代码"
    from datetime import datetime
    generated_at = datetime.now().astimezone()
    core.created = generated_at
    core.modified = generated_at
    for page_index, page in enumerate(rendered):
        lines = page.split("\n")
        docx_helpers.add_header_paragraph(doc, lines[0], page_break_before=(page_index > 0))
        for line in lines[1:]:
            docx_helpers.add_code_paragraph(doc, line)
    docx_path = output_dir / f"{SOFTWARE_FULL_NAME}-源代码鉴别材料-前后30页-V{SOFTWARE_VERSION}.docx"
    doc.save(docx_path)

    print(f"鉴别材料：{page_count} 页")
    print(f"  前段：{front_end} 行 / {len(front_pages)} 页（末页落在文件边界）")
    print(f"  后段：{len(all_lines) - back_start} 行 / {len(back_pages)} 页（首页落在文件边界）")
    print(f"已生成：{txt_path}")
    print(f"已生成：{docx_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
