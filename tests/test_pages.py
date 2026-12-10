"""验证发布包只含合成样本，入口在 GitHub 项目子路径下可用。"""
import json
from html.parser import HTMLParser

import pytest

from app.core import Account, load_config
from app.service import Service
from app.store import Store
from scripts.build_pages import ROOT, build


class Assets(HTMLParser):
    """提取浏览器会请求的脚本、样式和导航资源。"""

    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        """输入开始标签，记录资源和链接；不执行 HTML。"""
        self.urls.extend(value for name, value in attrs if name in ("src", "href"))


def test_public_build_has_synthetic_fixtures_and_relative_assets(tmp_path, monkeypatch):
    """从独立临时库打包，验证样本、完整工作台与发布资源的闭包。"""
    monkeypatch.setenv("GITHUB_SHA", "test-commit")
    output = tmp_path / "site"
    seed = build(output)
    assert (len(seed["cases"]), len(seed["accounts"]), len(seed["evidence"])) == (9, 8, 36)
    assert all(item["token"].startswith("demo-") for item in seed["accounts"])
    assert set(path.name for path in output.iterdir()) == {
        "index.html", "app.js", "style.css", "pages-demo.js", "pages-data.js",
        "api.html", "openapi.json", "build.json", ".nojekyll",
    }
    html = (output / "index.html").read_text(encoding="utf-8")
    assert html.index("pages-data.js") < html.index("pages-demo.js") < html.index("app.js")
    assert 'id="reset-demo"' in html and "数据与操作仅保存在此浏览器" in html
    assert all(f'data-tab="{tab}"' in html for tab in ("returns", "handoffs", "evidence"))
    parser = Assets()
    parser.feed(html)
    for url in parser.urls:
        assert url.startswith("./")
        assert (output / url.split("?")[0]).is_file()
    manifest = json.loads((output / "build.json").read_text())
    assert manifest["commit"] == "test-commit"
    assert manifest["mode"] == "browser-local-synthetic-demo"
    schema = json.loads((output / "openapi.json").read_text())
    assert "/api/returns/{case_id}/handoffs" in schema["paths"]
    # 与真实后端的基础场景一致，包括异常原因与客户归属。
    store = Store(tmp_path / "expected.sqlite3")
    config = load_config()
    store.initialize(config)
    service = Service(store, config)
    reference = service.list_cases(Account.model_validate(config["accounts"][0]))
    for actual, expected in zip(seed["cases"], reference, strict=True):
        assert actual["case"]["id"] == expected["case"]["id"]
        assert actual["case"]["customer_id"] == expected["case"]["customer_id"]
        assert actual["assessment"]["stage"] == expected["assessment"]["stage"]
        assert actual["assessment"]["reasons"] == expected["assessment"]["reasons"]


def test_build_rejects_source_overwrite():
    """错误的构建输出参数不能覆盖源码。"""
    for path in (ROOT, ROOT.parent, ROOT / "app" / "static"):
        with pytest.raises(ValueError):
            build(path)


def test_build_rejects_non_demo_credentials(tmp_path, monkeypatch):
    """误配真实凭证时直接阻止生成公开包。"""
    config = load_config()
    config["accounts"][0]["token"] = "private-example"
    monkeypatch.setattr("scripts.build_pages.load_config", lambda: config)
    with pytest.raises(ValueError, match="合成演示身份"):
        build(tmp_path / "site")
