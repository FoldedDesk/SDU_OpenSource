"""真实 RAG 联调：知识检索、现有模型引用生成、业务工具、人工确认与用户隔离。"""
import re
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core import Account  # noqa: E402
from app.main import create_app  # noqa: E402


def verify():
    """调用配置中的真实模型，验证工具草案与人工确认；不可用或错误时以非零状态退出。"""
    with TemporaryDirectory(prefix="guixu-agent-live-") as directory:
        application = create_app(Path(directory) / "live.sqlite3")
        application.state.config["auth"]["demo_accounts_enabled"] = False
        application.state.config["auth"]["demo_password_env"] = ""
        with TestClient(application, headers={"X-Requested-With": "guixu"}) as client:
            password = secrets.token_urlsafe(24)
            for account_id in ("support", "risk"):
                account = next(account for account in client.app.state.config["accounts"] if account["id"] == account_id)
                client.app.state.auth.create_user(account_id, password, Account.model_validate(account))
            assert client.post("/api/auth/login", json={"username": "support", "password": password}).status_code == 200
            knowledge = client.post("/api/agent/chat", json={"message": "仓库签收是否代表商品验收通过和退款到账？请根据本轮知识库资料回答，并用[K1]等编号引用依据。"})
            assert knowledge.status_code == 200, knowledge.text
            retrieved = knowledge.json()["data"]
            assert retrieved["architecture"] == "rag" and retrieved["extra_models"] == []
            assert retrieved["citations"] and re.search(r"\[K\d+\]", retrieved["answer"]), retrieved
            assert retrieved["trace"][0]["tool"] == "retrieve_knowledge"
            response = client.post("/api/agent/chat", json={"message": "请调用 get_return 查询 RET-1004 的规则冲突，再调用 prepare_handoff，指定 risk，生成待我确认的交接草案。用中文简要说明当前状态与下一步，不要声称已执行交接。"})
            assert response.status_code == 200, response.text
            result = response.json()["data"]
            assert result["execution"] == "live_model"
            assert any(row["tool"] == "get_return" and row["status"] == "ok" for row in result["trace"]), result
            assert result["proposals"], result
            assert client.get("/api/handoffs").json()["data"] == []
            proposal = result["proposals"][0]["proposal"]
            handoff = client.post(f"/api/returns/{proposal['case_id']}/handoffs", json={key: proposal[key] for key in ("assignee_id", "unresolved_items")}).json()["data"]
            client.post("/api/auth/logout", json={})
            assert client.post("/api/auth/login", json={"username": "risk", "password": password}).status_code == 200
            assert client.post(f"/api/handoffs/{handoff['id']}/accept", json={}).status_code == 200
            assert client.post(f"/api/handoffs/{handoff['id']}/resolve", json={"note": "已核对规则范围，保留原始版本并等待原流程审批"}).status_code == 200
            assert len(client.get(f"/api/returns/{proposal['case_id']}/audit").json()["data"]) == 4
            assert client.get(f"/api/agent/conversations/{result['conversation_id']}").status_code == 404
            print(f"PASS：RAG 知识召回与来源引用，复用 {result['provider']}/{result['model']}，额外模型 0；工具 {[row['tool'] for row in result['trace']]}，人工确认/本人签核/审计/对话隔离")
            print("RAG 回答：" + retrieved["answer"][:600])
            print("模型回答：" + result["answer"][:600])


if __name__ == "__main__":
    verify()
