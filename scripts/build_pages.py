"""构建 GitHub Pages 系统演示；只导出新建临时库的合成样本。"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import Account, load_config  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import now_utc  # noqa: E402
from app.service import Service  # noqa: E402
from app.store import Store  # noqa: E402


def build(output: Path) -> dict:
    """输入输出目录，构建静态工作台并返回样本；禁止覆盖源码或读取用户业务库。"""
    output = output.resolve()
    if ROOT.is_relative_to(output) or (output.is_relative_to(ROOT) and output != ROOT / "_site"):
        raise ValueError("构建目录不能覆盖仓库或应用源码")
    config = load_config()
    # 公开演示只允许预置 demo 凭证，避免未来配置变更泄露真实登录信息。
    if any(not account["token"].startswith("demo-") for account in config["accounts"]):
        raise ValueError("Pages 只能发布公开的合成演示身份")
    with TemporaryDirectory(prefix="guixu-pages-") as directory:
        store = Store(Path(directory) / "synthetic.sqlite3")
        store.initialize(config)
        service = Service(store, config)
        actor = Account.model_validate(config["accounts"][0])
        seed = dict(
            built_at=now_utc().isoformat(), accounts=config["accounts"],
            cases=service.list_cases(actor), evidence=service.evidence,
            pilot={key: config["pilot"][key] for key in ("snapshot_max_age_hours", "handoff_sla_hours")},
        )
    assets = ROOT / "app" / "static"
    digest = hashlib.sha256(json.dumps(seed, sort_keys=True).encode())
    for name in ("index.html", "app.js", "style.css", "pages-demo.js"):
        digest.update((assets / name).read_bytes())
    seed["version"] = digest.hexdigest()[:16]
    output.mkdir(parents=True, exist_ok=True)
    for name in ("app.js", "style.css", "pages-demo.js"):
        shutil.copyfile(assets / name, output / name)
    payload = json.dumps(seed, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    (output / "pages-data.js").write_text(f"globalThis.__GUIXU_PAGES_DATA__ = {payload};\n", encoding="utf-8")
    index = (assets / "index.html").read_text(encoding="utf-8")
    index = index.replace('<script src="./app.js" defer></script>',
                          '<script src="./pages-data.js" defer></script>\n'
                          '  <script src="./pages-demo.js" defer></script>\n'
                          '  <script src="./app.js" defer></script>')
    index = index.replace('href="/docs"', 'href="./api.html"').replace("查看 API 文档 ↗", "接口参考")
    index = index.replace("本地合成演示", "在线系统演示")
    index = index.replace('<button id="refresh"', '<div class="actions"><button id="reset-demo" class="button secondary">重置演示</button><button id="refresh"')
    index = index.replace('↻ 刷新视图</button></div>', '↻ 刷新视图</button></div></div>')
    index = index.replace("使用文档访谈与本地样例进行规则解释；数据有独立同步时间，真实业务指标仍待验证。",
                          "在线体验完整协同流程。合成数据与操作仅保存在此浏览器，可随时重置演示。")
    for name in ("style.css", "pages-data.js", "pages-demo.js", "app.js"):
        index = index.replace(f'./{name}"', f'./{name}?v={seed["version"]}"')
    (output / "index.html").write_text(index, encoding="utf-8")
    # 参考页保留原工作台入口；Pages 不伪装成运行中的 FastAPI HTTP 服务。
    schema = create_app().openapi()
    (output / "openapi.json").write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
    (output / "api.html").write_text('''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>归序 · 接口参考</title>
<style>body{font:16px/1.7 system-ui;max-width:760px;margin:48px auto;padding:24px;color:#21362f}a{color:#216a55}code{overflow-wrap:anywhere}</style>
<a href="./">返回系统工作台</a><h1>FastAPI 接口参考</h1>
<p>在线演示在浏览器中回放合成数据与人工交接。这里提供接口定义；真实 HTTP 接口与 SQLite 持久化需启动仓库中的 FastAPI 服务。</p>
<p><a href="./openapi.json">查看 OpenAPI 定义</a> · <a href="https://github.com/FoldedDesk/SDU_OpenSource#启动">本地运行说明</a></p>
</html>''', encoding="utf-8")
    manifest = dict(version=seed["version"], commit=os.environ.get("GITHUB_SHA", "local"),
                    cases=len(seed["cases"]), accounts=len(seed["accounts"]), evidence=len(seed["evidence"]),
                    mode="browser-local-synthetic-demo")
    (output / "build.json").write_text(json.dumps(manifest), encoding="utf-8")
    (output / ".nojekyll").touch()
    return seed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "_site")
    result = build(parser.parse_args().output)
    print(f"Pages 系统演示已构建：{len(result['cases'])} 个场景，{len(result['accounts'])} 个身份，{len(result['evidence'])} 条证据")
