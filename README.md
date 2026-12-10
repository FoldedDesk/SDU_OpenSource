# 归序 · 退货验收与售后协调智能体

FastAPI + SQLite + 真实模型工具调用。包含注册登录、独立会话、智能体对话、退货查询、异常核对、人工交接、本人签核和审计。保留 docs 中的 9 个合成场景及 36 条访谈依据，未连接真实 OMS/WMS。

## 启动

需要 Python 3.11+、[uv](https://docs.astral.sh/uv/) 和可用的模型服务。默认连接本机 Ollama 兼容服务的 `qwen3.5:4b`，也支持兼容 OpenAI 的模型接口。

```bash
uv sync --locked
# 首次创建一个内部岗位账号，密码在终端交互输入，不写入代码：
uv run python scripts/create_user.py --account manager
uv run python -m app
```

打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)，先登录或注册。macOS 也可用 `start.command` 启动。新注册账号固定为独立客户，不会自动绑定其他客户的演示订单；内部岗位由管理员在服务器上通过 `create_user.py` 创建。

要体验多岗位交接，可分别创建 `support` 和 `risk` 账号。仅在本机合成演示时，也可显式设置 `SDU_DEMO_PASSWORD` 环境变量，在首次启动时创建八个预置账号；密码至少 10 字符，不设置该变量则不会创建预置密码。重启不覆盖已有账号密码。

配置在 `config.yaml`；部署时可用环境变量覆盖：

| 变量 | 用途 |
| --- | --- |
| `SDU_MODEL_PROVIDER` | `ollama` 或 `openai` |
| `SDU_MODEL_BASE_URL` | Ollama 服务根地址，或兼容 API 的 `/v1` 地址 |
| `SDU_MODEL_NAME` | 模型名称 |
| `SDU_MODEL_API_KEY` | 兼容 API 密钥，只在服务端环境中设置 |
| `SDU_PUBLIC_ORIGIN` | 公网系统完整来源，例如 `https://agent.example.com` |
| `SDU_COOKIE_SECURE` | 公网 HTTPS 部署设置 `true`，本机 HTTP 联调为 `false` |

## 智能体怎么工作

登录后默认进入“智能体助手”，输入“查询 RET-1004 的规则冲突，整理依据并准备交给风险专员”。模型可自主调用 `search_returns`、`get_return`、`lookup_evidence`、`prepare_handoff`。工具列表和每次执行均按服务端登录岗位校验。

回复中可展开工具调用与资料依据。`prepare_handoff` 只生成草案，点击“确认创建人工交接”后才写入待办。退出后用指定接手人的账号登录，在“人工交接”中确认接手，再记录处理结果；运营经理或风险专员可查看审计链。智能体不能代签、退款、认定欺诈或处罚账号。

对话、工具轨迹、账号与交接保存在 SQLite，重启后保留。密码使用 Argon2 哈希；随机会话通过 HttpOnly Cookie 传递，数据库只存会话摘要；退出和到期后会话失效。客户的订单字段、对话和模型输入均按当前账号隔离，客户端无法选择岗位或伪造签核人。旧 `demo-*` Bearer 凭证默认停用，只在隔离的历史业务回归测试中显式启用。

模型不可用会明确返回错误，不会切换到模板回答来冒充模型运行。业务状态解释仍使用规则校验作为事实依据，模型负责理解问题、选择工具和形成建议。模型建议需要人工复核，合成样本不代表业务验收或真实收益。

## 验证

```bash
uv run pytest -q
uv run ruff check .
uv run python scripts/verify_demo.py
# 需要真实模型服务；使用临时库，不改动工作区业务记录：
uv run python scripts/verify_agent.py
```

测试中的模型替身用于验证权限与工具契约；`verify_agent.py` 会实际调用配置的模型，验证“账号登录 → 模型查单 → 生成交接草案 → 人工确认 → 本人接手 → 处理与审计 → 对话隔离”。模型不可达时该脚本失败。

## GitHub 发布与后端部署

GitHub 用于保存源码、运行 CI 和发布版本。**GitHub Pages 无法运行 FastAPI、服务端会话、SQLite 或本机模型，因此本系统不再使用静态回放替代后端。** 公网运行需要可运行 Python/Docker 的服务器，并且该服务器必须能访问配置的模型；远程服务器无法直接连接开发电脑的 `127.0.0.1`。

仓库包含 Dockerfile 和 Compose：

```bash
cp .env.example .env
# 编辑 .env 配置模型地址和系统来源；不要提交密钥。
docker compose up -d --build
docker compose exec web .venv/bin/python scripts/create_user.py --account manager
```

默认仅监听服务器本机 `127.0.0.1:8000`，由 HTTPS 反向代理对外提供服务；部署后填写正确的 `SDU_PUBLIC_ORIGIN` 并开启 `SDU_COOKIE_SECURE=true`。SQLite 数据保存在独立卷，账号、对话、交接和审计共享持久化。支持单实例演示，不宣称已完成多实例生产部署。

## 接口与原始资料

完整定义：[本机 Swagger](http://127.0.0.1:8000/docs)；业务接口使用统一 `ok/data/error` JSON，业务请求须登录。Cookie 写请求携带 `X-Requested-With: guixu`，浏览器跨站写入会被拒绝。

| 接口 | 用途 |
| --- | --- |
| `POST /api/auth/register`、`/login`、`/logout` | 注册、登录与退出 |
| `GET /api/auth/session`、`/api/accounts` | 当前账号、授权接手人 |
| `POST /api/agent/chat` | 真实模型工具循环 |
| `GET /api/agent/conversations`、`/{id}` | 本人对话和工具轨迹 |
| `GET /api/returns`、`/{id}` | 授权退货查询、详情及异常 |
| `POST /api/returns/{id}/handoffs` | 人工确认创建交接 |
| `POST /api/handoffs/{id}/accept`、`/resolve` | 指定人员确认接手、完成处理 |
| `GET /api/returns/{id}/audit` | 运营经理与风险专员读取审计 |

依据为 [训练记录](docs/ecommerce-returns-fde-training.md)、[业务挖掘报告](docs/退货验收与售后协同-业务挖掘报告.md)、[现场调研报告](docs/退货验收与售后协同-现场调研报告.md)。原七份 Excel 保留在 [docs](docs/readme.md)，不作为系统首页。6→3 天、42%→20%、99% 都是待验证的访谈目标。

演示约定：快照超过 12 小时转人工，交接 4 小时未确认标记升级运营经理；原始事实不随重启更新。最常见问题为模型服务未启动、模型地址不可达、端口占用、HTTPS Cookie 设置与实际访问协议不一致。
