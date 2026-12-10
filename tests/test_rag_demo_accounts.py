"""知识库先检索后生成、来源隔离与各角色独立体验凭证的集成回归。"""
import json

import pytest
from fastapi.testclient import TestClient

from app.core import Account, load_config
from app.main import create_app
from app.rag import KnowledgeBase

HEADERS = {"X-Requested-With": "guixu"}


@pytest.fixture
def demo(tmp_path, monkeypatch):
    """在隔离库中显式启用公开角色体验；不改变本机账号。"""
    monkeypatch.setenv("SDU_ENABLE_DEMO_ACCOUNTS", "true")
    monkeypatch.delenv("SDU_DEMO_PASSWORD", raising=False)
    with TestClient(create_app(tmp_path / "demo.sqlite3"), headers=HEADERS) as client:
        yield client


def test_each_demo_role_has_a_distinct_working_username_and_password(demo):
    """八个公开体验账号的密码各异，登录后岗位及客户订单归属正确，不能串用密码。"""
    response = demo.get("/api/auth/demo-accounts")
    assert response.status_code == 200
    catalog = response.json()["data"]
    assert catalog["enabled"] is True and len(catalog["accounts"]) == 8
    rows = catalog["accounts"]
    assert len({row["username"] for row in rows}) == 8
    assert len({row["password"] for row in rows}) == 8
    for index, row in enumerate(rows):
        wrong = rows[(index + 1) % len(rows)]["password"]
        assert demo.post("/api/auth/login", json={"username": row["username"], "password": wrong}).status_code == 401
        result = demo.post("/api/auth/login", json={"username": row["username"], "password": row["password"]})
        assert result.status_code == 200
        assert result.json()["data"]["id"] == row["id"]
        assert result.json()["data"]["role"] == row["role"]
        cases = demo.get("/api/returns").json()["data"]
        assert len(cases) == ({"customer-a": 5, "customer-b": 4}.get(row["id"], 9))
        demo.post("/api/auth/logout", json={})


def test_demo_accounts_disabled_by_default_and_retired_on_restart(tmp_path, monkeypatch):
    """关闭演示模式隐藏凭证、撤销既有演示会话，并禁止公开密码继续登录。"""
    monkeypatch.delenv("SDU_DEMO_PASSWORD", raising=False)
    monkeypatch.delenv("SDU_ENABLE_DEMO_ACCOUNTS", raising=False)
    path = tmp_path / "modes.sqlite3"
    with TestClient(create_app(path), headers=HEADERS) as client:
        assert client.get("/api/auth/demo-accounts").json()["data"] == {"enabled": False, "accounts": []}
    monkeypatch.setenv("SDU_ENABLE_DEMO_ACCOUNTS", "true")
    with TestClient(create_app(path), headers=HEADERS) as client:
        credentials = client.get("/api/auth/demo-accounts").json()["data"]["accounts"][0]
        client.post("/api/auth/login", json={key: credentials[key] for key in ("username", "password")})
        cookie = client.cookies.get("guixu_session")
    monkeypatch.setenv("SDU_ENABLE_DEMO_ACCOUNTS", "false")
    with TestClient(create_app(path), headers=HEADERS) as client:
        client.cookies.set("guixu_session", cookie)
        assert client.get("/api/me").status_code == 401
        assert client.post("/api/auth/login", json={key: credentials[key] for key in ("username", "password")}).status_code == 401
        assert client.get("/api/auth/demo-accounts").json()["data"]["accounts"] == []


def test_enabling_demo_preserves_existing_private_account_password(tmp_path, monkeypatch):
    """已有内部账号不会被公开演示初始化覆盖，也不向页面展示其不匹配的预置密码。"""
    monkeypatch.delenv("SDU_ENABLE_DEMO_ACCOUNTS", raising=False)
    monkeypatch.delenv("SDU_DEMO_PASSWORD", raising=False)
    with TestClient(create_app(tmp_path / "private.sqlite3"), headers=HEADERS) as client:
        account = next(row for row in client.app.state.config["accounts"] if row["id"] == "manager")
        private_password = "Private-manager-test-2026!"
        client.app.state.auth.create_user("manager", private_password, Account.model_validate(account))
        client.app.state.config["auth"]["demo_accounts_enabled"] = True
        client.app.state.auth.initialize_demo_accounts()
        rows = client.get("/api/auth/demo-accounts").json()["data"]["accounts"]
        assert "manager" not in {row["id"] for row in rows}
        assert private_password not in json.dumps(rows)
        assert client.post("/api/auth/login", json={"username": "manager", "password": private_password}).status_code == 200


def test_knowledge_sources_and_customer_retrieval_acl():
    """通用流程可以召回原文及行号；客户只检索公开知识，内部访谈不进入排序。"""
    config = load_config()
    kb = KnowledgeBase(config)
    customer = Account.model_validate(config["accounts"][-1])
    staff = Account.model_validate(config["accounts"][0])
    rows = kb.search("仓库签收是否代表商品验收通过和退款到账", customer)
    assert rows and rows[0]["heading"] == "仓库签收与商品验收"
    assert all(row["source"] == "docs/退货售后知识库.md" for row in rows)
    assert all(row["line"] > 0 and row["text"] for row in rows)
    assert kb.status(customer)["documents"] == 1
    assert kb.status(staff)["documents"] == 4
    assert kb.status(staff)["extra_models"] == []
    assert kb.search("unfindable_f849c603_knowledge", customer) == []
    assert all("prompt.md" not in chunk["source"] for chunk in kb.chunks)


def test_rag_retrieves_before_single_existing_model_and_persists_sources(demo, monkeypatch):
    """RAG 必须在调用生成模型之前检索，引用片段在回复及历史中一致，不调用嵌入模型。"""
    row = demo.get("/api/auth/demo-accounts").json()["data"]["accounts"][-1]
    demo.post("/api/auth/login", json={key: row[key] for key in ("username", "password")})
    seen = []
    def complete(messages, tools, timeout):
        """检查真正发往生成模型的已授权上下文，返回可验证的测试引用。"""
        seen.append(messages)
        reference = next(message["content"] for message in messages if "本轮知识库检索资料" in message["content"])
        assert "签收不等于商品验收通过" in reference
        assert "ecommerce-returns-fde-training.md" not in reference
        assert "score" in reference and "K1" in reference
        return {"role": "assistant", "content": "仓库签收与商品验收是不同节点，签收不代表退款到账[K1]。"}
    monkeypatch.setattr(demo.app.state.agent.model, "complete", complete)
    result = demo.post("/api/agent/chat", json={"message": "仓库签收是否代表商品验收通过和退款到账"})
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert len(seen) == 1 and data["architecture"] == "rag" and data["extra_models"] == []
    assert data["trace"][0]["tool"] == "retrieve_knowledge"
    assert data["citations"] and data["citations"][0]["citation"] == "K1"
    history = demo.get(f"/api/agent/conversations/{data['conversation_id']}").json()["data"]
    assert history[-1]["trace"][0]["result"]["citations"] == data["citations"]


def test_rag_rejects_invented_citation(demo, monkeypatch):
    """模型编造本轮未检索到的引用时明确失败，不能伪造来源留痕。"""
    row = demo.get("/api/auth/demo-accounts").json()["data"]["accounts"][0]
    demo.post("/api/auth/login", json={key: row[key] for key in ("username", "password")})
    monkeypatch.setattr(demo.app.state.agent.model, "complete", lambda *_: {"role": "assistant", "content": "退款保证即时到账[K99]。"})
    result = demo.post("/api/agent/chat", json={"message": "仓库签收是否代表退款到账"})
    assert result.status_code == 502 and result.json()["error"]["code"] == "INVALID_CITATION"
    assert demo.get("/api/agent/conversations").json()["data"] == []


def test_knowledge_rejects_source_outside_docs(tmp_path):
    """索引配置不能越过 docs 根目录读取其他文件。"""
    config = load_config()
    config["rag"]["customer_sources"] = ["../outside.md"]
    with pytest.raises(ValueError, match="白名单"):
        KnowledgeBase(config, root=tmp_path)
