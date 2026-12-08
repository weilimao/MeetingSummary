from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = ROOT / "frontend"
FRONTEND_SRC = FRONTEND_DIR / "src"
FRONTEND_DIST = FRONTEND_DIR / "dist"


def test_frontend_source_modules_under_line_limit() -> None:
    files = [
        p
        for p in sorted(FRONTEND_SRC.rglob("*"))
        if p.is_file() and p.suffix in {".ts", ".tsx", ".css"}
    ]
    assert files, "Expected TypeScript/CSS files in frontend/src"
    for path in files:
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        assert line_count <= 500, f"{path.relative_to(ROOT)} has {line_count} lines (> 500)"


def test_no_native_select_elements_in_react_components() -> None:
    tsx_files = sorted((FRONTEND_SRC / "components").rglob("*.tsx"))
    assert tsx_files
    for path in tsx_files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"<select\b", text), (
            f"Found native <select> in {path.relative_to(ROOT)}; use Ant Design <Select> instead"
        )


def test_react_production_dist_built_and_referenced() -> None:
    dist_index = FRONTEND_DIST / "index.html"
    assert dist_index.is_file(), "Expected built frontend/dist/index.html"
    html = dist_index.read_text(encoding="utf-8")
    assets = re.findall(r"/static/assets/([^\"']+)", html)
    assert any(name.endswith(".js") for name in assets), "Missing JS bundle in dist/index.html"
    assert any(name.endswith(".css") for name in assets), "Missing CSS bundle in dist/index.html"
    for name in assets:
        assert (FRONTEND_DIST / "assets" / name).is_file(), f"Missing built asset: {name}"


def test_fullscreen_and_responsive_rules_present() -> None:
    global_css = (FRONTEND_SRC / "styles" / "global.css").read_text(encoding="utf-8")
    assert "width: 100%" in global_css
    assert "height: 100dvh" in global_css
    assert ".split-workbench" in global_css
    assert "@media (max-width: 1023px)" in global_css
    assert "@media (max-width: 600px)" in global_css
