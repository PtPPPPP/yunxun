from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.count_source_lines import (
    LINES_PER_PAGE,
    SOFTWARE_FULL_NAME,
    SOFTWARE_VERSION,
    calculate_statistics,
    collect_source_files,
    generate_materials,
    page_boundaries,
)


class CopyrightSourceMaterialTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source_files = collect_source_files()
        self.statistics = calculate_statistics(self.source_files)

    def test_discovery_is_stable_and_excludes_non_product_code(self) -> None:
        first_paths = [item.relative_path.as_posix() for item in self.source_files]
        second_paths = [item.relative_path.as_posix() for item in collect_source_files()]

        self.assertEqual(first_paths, second_paths)
        self.assertTrue(first_paths)
        self.assertFalse(any("/tests/" in f"/{path}/" for path in first_paths))
        self.assertNotIn("frontend/package-lock.json", first_paths)
        self.assertNotIn("frontend/vite.config.js", first_paths)
        self.assertNotIn("frontend/vite.config.d.ts", first_paths)

    def test_boundary_pages_cover_business_modules_and_leave_styles_in_the_middle(self) -> None:
        offset = 0
        business = {"业务服务", "业务数据访问", "业务组件", "前端主页面"}
        ends = page_boundaries(self.statistics)
        windows = ((1, ends[29]), (ends[-31] + 1, ends[-1]))
        first_window_files = set()
        counts = [0, 0]
        for item in self.source_files:
            end = offset + item.line_count
            if end <= windows[0][1]:
                first_window_files.add(item.relative_path.as_posix())
            if item.path.suffix == ".css":
                self.assertGreaterEqual(offset, 1600)
                self.assertGreaterEqual(self.statistics.total_lines - end, 1600)
            if item.category in business:
                for index, (first, last) in enumerate(windows):
                    counts[index] += max(0, min(end, last) - max(offset + 1, first) + 1)
            offset = end
        self.assertTrue({
            "backend/app/repositories_records.py", "backend/app/repositories_trash.py",
            "backend/app/repositories_economics.py", "backend/app/services/farm.py",
        }.issubset(first_window_files))
        for count in counts:
            self.assertGreaterEqual(count, 1200)

    def test_generated_material_has_valid_headers_and_pagination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            source_path, manifest_path = generate_materials(
                Path(temporary_directory), self.source_files, self.statistics
            )
            content = source_path.read_text(encoding="utf-8").rstrip("\n")
            pages = content.split("\n\f\n")

            self.assertEqual(len(pages), self.statistics.total_pages)
            for page_number, page in enumerate(pages, start=1):
                lines = page.splitlines()
                self.assertEqual(
                    lines[0],
                    f"{SOFTWARE_FULL_NAME} {SOFTWARE_VERSION}    第 {page_number} 页 / 共 {self.statistics.total_pages} 页",
                )
                self.assertGreaterEqual(len(lines[1:]), LINES_PER_PAGE)
                self.assertLessEqual(len(lines[1:]), LINES_PER_PAGE + 1)

            manifest = manifest_path.read_text(encoding="utf-8")
            self.assertIn(f"软件全称：{SOFTWARE_FULL_NAME}", manifest)
            self.assertIn(f"版本号：{SOFTWARE_VERSION}", manifest)


if __name__ == "__main__":
    unittest.main()
