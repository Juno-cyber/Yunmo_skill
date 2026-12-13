#!/usr/bin/env python3
"""Tests for visual presets, image conversion, hybrid card rendering, sanitizer, and overlap guards."""

import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import compose_page
import epaper_utils
import img_to_epaper
import install_skill
import quick_page_builder as builder
import quote_fetcher
import render_card


class VisualGuardTests(unittest.TestCase):
    def test_sanitize_removes_emoji_and_replaces_unsafe_punctuation(self):
        raw = "早安·世界—测试🎉"
        bad = epaper_utils.find_unsafe_glyphs(raw)
        self.assertIn("·", bad)
        self.assertIn("—", bad)
        self.assertIn("🎉", bad)
        cleaned = epaper_utils.sanitize_text(raw)
        self.assertEqual(cleaned, "早安-世界-测试")
        self.assertEqual(epaper_utils.find_unsafe_glyphs(cleaned), [])

    def test_overlap_detection_flags_colliding_text_but_allows_card_frames(self):
        overlapping = (
            'clear\n'
            'text id=a text="第一行文字" x=16 y=20 font_size=16\n'
            'text id=b text="撞在一起了" x=20 y=24 font_size=16\n'
            'refresh\n'
        )
        cmds = builder.parse_layout(overlapping, 6)
        warnings = builder.analyze_layout_warnings(cmds)
        self.assertTrue(any("overlap:" in w for w in warnings), warnings)

        framed = (
            'clear\n'
            'rect id=frame x=8 y=8 w=280 h=112 filled=false\n'
            'text id=a text="安全框内标题" x=20 y=20 font_size=16 max_width=256\n'
            'text id=b text="框内正文" x=20 y=52 font_size=12 max_width=256\n'
            'refresh\n'
        )
        cmds_ok = builder.parse_layout(framed, 6)
        self.assertEqual(builder.analyze_layout_warnings(cmds_ok), [])

    def test_align_center_x148_error_includes_helpful_hint(self):
        bad_center = 'text id=t text="你好云墨世界" x=148 y=40 font_size=16 align=center\n'
        with self.assertRaisesRegex(builder.BuildError, "x=10 max_width=276"):
            builder.parse_layout(bad_center, 6)

    def test_builder_check_strict_sanitize_and_preview_png(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            layout_path = os.path.join(tmpdir, "sample.layout")
            preview_path = os.path.join(tmpdir, "preview.png")
            with open(layout_path, "w", encoding="utf-8") as handle:
                handle.write(
                    'clear\n'
                    'text id=t text="晴 24C · 专注模式🔥" x=16 y=12 font_size=16\n'
                    'hline id=sep x1=16 x2=280 y=36 width=1\n'
                    'pixart id=ic art=coffee x=16 y=50\n'
                    'text id=sub text="慢慢来比较快" x=52 y=56 font_size=12\n'
                    'refresh\n'
                )
            # Without --sanitize, --strict rejects unsafe glyphs
            with self.assertRaisesRegex(builder.BuildError, "strict layout check failed"):
                builder.main(["192.168.1.20", "6", layout_path, "--check", "--strict"])
            # With --sanitize, --strict passes and --preview produces valid PNG
            rc = builder.main(["192.168.1.20", "6", layout_path, "--check", "--strict", "--sanitize", "--preview", preview_path])
            self.assertEqual(rc, 0)
            with open(preview_path, "rb") as handle:
                data = handle.read()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))


class ComposePageTests(unittest.TestCase):
    def _run_preset(self, argv):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_layout = os.path.join(tmpdir, "out.layout")
            out_png = os.path.join(tmpdir, "out.png")
            rc = compose_page.main(argv + ["--out", out_layout, "--preview", out_png])
            self.assertEqual(rc, 0)
            with open(out_layout, encoding="utf-8") as handle:
                text = handle.read()
            commands = builder.parse_layout(text, 6, sanitize=False)
            warnings = builder.analyze_layout_warnings(commands)
            self.assertEqual(warnings, [], f"unexpected warnings for {argv}: {warnings}\n{text}")
            with open(out_png, "rb") as handle:
                self.assertTrue(handle.read().startswith(b"\x89PNG\r\n\x1a\n"))
            return text, commands

    def test_all_presets_produce_zero_warning_layouts(self):
        clock_txt, _ = self._run_preset([
            "--preset", "clock", "--icon", "coffee",
            "--title", "晴 24C·北京", "--text", "记得多喝温水，保持轻松专注节奏🎉", "--footer", "桌面模式",
        ])
        self.assertIn("dynamic_type=clock", clock_txt)
        self.assertIn("dynamic_type=date", clock_txt)
        self.assertNotIn("·", clock_txt)

        self._run_preset([
            "--preset", "todo", "--title", "今日重点事项",
            "--items", "[x] 发周报,取顺丰快递,修登录Bug,晚上散步30分钟",
            "--done", "1", "--footer", "稳步推进",
        ])
        self._run_preset([
            "--preset", "quote", "--frame", "--icon", "book",
            "--text", "这是一段非常非常非常长的句子测试自动换行和自动字号选择会不会越界或者碰撞测试",
            "--footer", "一言-测试来源",
        ])
        self._run_preset([
            "--preset", "countdown", "--title", "产品发布", "--subtitle", "距离众筹上线",
            "--value", "18 天", "--progress", "65", "--footer", "2026-12-25",
        ])
        self._run_preset([
            "--preset", "dashboard", "--title", "室内环境",
            "--metrics", "温度:24C,湿度:52%,空气:优", "--footer", "客厅",
        ])
        self._run_preset([
            "--preset", "dashboard", "--title", "本周专注",
            "--bars", "一:2,二:4,三:3,四:5,五:4.5,六:2", "--footer", "小时",
        ])
        self._run_preset([
            "--preset", "status", "--icon", "bolt",
            "--title", "专注中", "--subtitle", "预计 16:00 结束", "--footer", "急事请留言",
        ])
        self._run_preset([
            "--preset", "photo", "--image", "pet_art", "--image-w", "96", "--image-h", "96",
            "--frame", "--title", "欢迎回家", "--text", "今天辛苦啦，喝杯茶休息一会", "--footer", "云墨相框",
        ])
        self._run_preset([
            "--preset", "brief", "--title", "今日简报", "--footer", "12-07",
            "--items", "固件升级至2.5.2.12,新增外置麦支持,上线千问实时语音",
        ])


class ImageAndCardTests(unittest.TestCase):
    def test_img_to_epaper_pgm_and_bmp_all_modes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a synthetic 32x32 P5 PGM gradient
            pgm_path = os.path.join(tmpdir, "grad.pgm")
            pixels = bytes((x * 8) & 0xFF for _ in range(32) for x in range(32))
            with open(pgm_path, "wb") as handle:
                handle.write(b"P5\n32 32\n255\n" + pixels)

            for mode in ("atkinson", "floyd", "bayer", "lineart", "crisp"):
                out_bin = os.path.join(tmpdir, f"{mode}.bin")
                out_png = os.path.join(tmpdir, f"{mode}.png")
                rc = img_to_epaper.main([
                    pgm_path, "--w", "64", "--h", "48", "--mode", mode,
                    "--fit", "cover", "--out", out_bin, "--preview", out_png,
                ])
                self.assertEqual(rc, 0)
                with open(out_bin, "rb") as handle:
                    raw = handle.read()
                self.assertEqual(len(raw), ((64 + 7) // 8) * 48)
                with open(out_png, "rb") as handle:
                    self.assertTrue(handle.read().startswith(b"\x89PNG\r\n\x1a\n"))

            compare_png = os.path.join(tmpdir, "compare.png")
            rc = img_to_epaper.main([pgm_path, "--w", "64", "--h", "48", "--compare", compare_png])
            self.assertEqual(rc, 0)
            with open(compare_png, "rb") as handle:
                self.assertTrue(handle.read().startswith(b"\x89PNG\r\n\x1a\n"))

            # Create a tiny uncompressed 4x4 24-bit BMP
            bmp_path = os.path.join(tmpdir, "tiny.bmp")
            w, h = 4, 4
            row_bytes = (w * 3 + 3) & ~3
            pixel_data = bytes([0, 0, 0, 255, 255, 255] * 2 + [0] * (row_bytes - 12)) * h
            file_size = 54 + len(pixel_data)
            header = b"BM" + struct.pack("<IHHI", file_size, 0, 0, 54)
            dib = struct.pack("<IIIHHIIIIII", 40, w, h, 1, 24, 0, len(pixel_data), 2835, 2835, 0, 0)
            with open(bmp_path, "wb") as handle:
                handle.write(header + dib + pixel_data)
            _, bmp_raw = img_to_epaper.convert_image_to_1bpp(bmp_path, 16, 16, mode="crisp")
            self.assertEqual(len(bmp_raw), 32)

    def test_render_card_all_styles_zero_warnings_and_exact_size(self):
        cases = [
            ["--style", "clock-card", "--badge", "BEIJING", "--icon", "sun", "--title", "晴 24C", "--text", "保持专注"],
            ["--style", "big-metric", "--badge", "DAYS LEFT", "--value", "42", "--progress", "70", "--title", "考研倒计时", "--footer", "进度 70%"],
            ["--style", "sparkline", "--badge", "FOCUS", "--values", "2,3.5,3,4.5,4,5,4.5", "--title", "本周专注"],
            ["--style", "heatmap", "--badge", "HABIT", "--cells", "1,1,0,1,1,1,1,0,1,1,1,1,1,1", "--title", "每日阅读"],
            ["--style", "poster-card", "--badge", "QUOTE", "--icon", "book", "--text", "人间有味是清欢。", "--footer", "诗词-宋 苏轼"],
            ["--style", "metric-grid", "--items", "温度:24C,湿度:55%,专注:3h,待办:2"],
            ["--style", "agent-brief", "--badge", "SUMMARY", "--title", "今日重构进展", "--items", "释放601KB空间,防残影局刷上线,新增抖动与模板", "--footer", "12-12 20:10"],
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            for idx, argv in enumerate(cases):
                out_bin = os.path.join(tmpdir, f"c{idx}.bin")
                out_layout = os.path.join(tmpdir, f"c{idx}.layout")
                out_png = os.path.join(tmpdir, f"c{idx}.png")
                rc = render_card.main(argv + [
                    "--name", f"card_{idx}", "--out-bin", out_bin, "--out-layout", out_layout, "--preview", out_png
                ])
                self.assertEqual(rc, 0)
                self.assertEqual(os.path.getsize(out_bin), 4736)
                with open(out_layout, encoding="utf-8") as handle:
                    text = handle.read()
                cmds = builder.parse_layout(text, 6)
                self.assertEqual(builder.analyze_layout_warnings(cmds), [])
                with open(out_png, "rb") as handle:
                    self.assertTrue(handle.read().startswith(b"\x89PNG\r\n\x1a\n"))
                if "clock-card" in argv:
                    self.assertIn("dynamic_type=clock", text)
                    self.assertIn("dynamic_type=date", text)

    def test_quote_fetcher_uses_builtin_asset_fallback(self):
        with mock.patch.object(quote_fetcher, "POOL", "/nonexistent/hermes/pool.md"):
            item = quote_fetcher.fetch_pool()
            self.assertTrue(item["text"])
            self.assertEqual(epaper_utils.find_unsafe_glyphs(item["text"]), [])
            self.assertEqual(epaper_utils.find_unsafe_glyphs(item["source"]), [])

    def test_install_skill_deploys_assets_and_new_scripts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target = os.path.join(tmpdir, "yunmo-control")
            install_skill.install(target, dry_run=False)
            self.assertTrue(os.path.isfile(os.path.join(target, "assets", "quotes_fallback.json")))
            self.assertTrue(os.path.isfile(os.path.join(target, "references", "visual-playbook.md")))
            for script in ("epaper_utils.py", "compose_page.py", "img_to_epaper.py", "render_card.py"):
                self.assertTrue(os.path.isfile(os.path.join(target, "scripts", script)), script)


if __name__ == "__main__":
    unittest.main()
