// Node 内置测试：回放同一浏览器适配器，不依赖测试专用业务实现。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import vm from "node:vm";

const dataScript = readFileSync(new URL("../_site/pages-data.js", import.meta.url), "utf8");
const adapter = readFileSync(new URL("../app/static/pages-demo.js", import.meta.url), "utf8");
const context = vm.createContext({ URL, crypto: webcrypto });
vm.runInContext(dataScript, context);
vm.runInContext(adapter, context);
const seed = JSON.parse(JSON.stringify(context.__GUIXU_PAGES_DATA__));
const plain = value => JSON.parse(JSON.stringify(value));
function fixture() {
  let clock = Date.parse(seed.built_at);
  const saved = new Map();
  const storage = { getItem: key => saved.get(key) || null, setItem: (key, value) => saved.set(key, value) };
  const create = () => context.GuiXuPagesDemoFactory(seed, { storage, now: () => clock });
  let demo = create();
  const actor = id => seed.accounts.find(account => account.id === id);
  return {
    actor, storage, saved, create,
    request: (path, body, id = "support") => demo.request(path, body, actor(id)),
    reload: () => { demo = create(); }, advance: hours => { clock += hours * 3600000; },
  };
}
const reject = (promise, status, code) => assert.rejects(promise, error => error.status === status && (!code || error.code === code));
const assign = (f, caseId = "RET-1004", assignee = "risk", text = "核对适用规则版本") => f.request(`/api/returns/${caseId}/handoffs`, { assignee_id: assignee, unresolved_items: text });

test("完整系统流程：解释、交接、本人接手、处理、审计、刷新持久化", async () => {
  const f = fixture(), original = plain(await f.request("/api/returns/RET-1004"));
  assert.equal(original.assessment.needs_human, true);
  const handoff = await assign(f);
  assert.equal(handoff.status, "pending");
  assert.equal(handoff.sender_task_complete, false);
  await reject(f.request(`/api/handoffs/${handoff.id}/accept`, {}, "manager"), 403, "ASSIGNEE_ONLY");
  await reject(f.request(`/api/handoffs/${handoff.id}/resolve`, { note: "已核对版本" }, "risk"), 409, "INVALID_TRANSITION");
  const accepted = await f.request(`/api/handoffs/${handoff.id}/accept`, {}, "risk");
  assert.equal(accepted.sender_task_complete, true);
  f.advance(0.1);
  const resolved = await f.request(`/api/handoffs/${handoff.id}/resolve`, { note: "已核对版本，待原流程审批" }, "risk");
  assert.equal(resolved.status, "resolved");
  assert.equal(resolved.context.signatory, "risk");
  assert.equal(resolved.context.human_modifications.length, 1);
  assert.ok(Date.parse(resolved.resolved_at) > Date.parse(resolved.accepted_at));
  f.reload();
  assert.equal((await f.request("/api/handoffs"))[0].status, "resolved");
  const trail = await f.request("/api/returns/RET-1004/audit", undefined, "risk");
  assert.deepEqual(plain(trail.map(row => row.action)), ["recommendation.created", "handoff.created", "handoff.accepted", "handoff.resolved"]);
  const after = plain(await f.request("/api/returns/RET-1004"));
  assert.deepEqual(after.case, original.case);
  assert.deepEqual(after.packages, original.packages);
  assert.equal(after.assessment.needs_human, true);
});

test("客户列表、详情、搜索、统计只投影本人订单", async () => {
  const f = fixture();
  for (const [customer, count, forbidden] of [["customer-a", 5, "RET-1009"], ["customer-b", 4, "RET-1002"]]) {
    const rows = await f.request("/api/returns", undefined, customer);
    assert.equal(rows.length, count);
    assert.equal((await f.request("/api/dashboard", undefined, customer)).total, count);
    assert.equal((await f.request(`/api/returns?q=${forbidden}`, undefined, customer)).length, 0);
    await reject(f.request(`/api/returns/${forbidden}`, undefined, customer), 404);
    for (const row of rows) {
      assert.deepEqual(Object.keys(row.case).sort(), ["category", "id", "order_id", "product", "snapshot_at"]);
      assert.equal(row.packages, undefined);
      assert.equal(row.assessment.reasons, undefined);
      assert.equal(row.assessment.evidence_refs, undefined);
      assert.equal(JSON.stringify(row).includes(forbidden), false);
    }
    for (const path of ["/api/handoffs", "/api/evidence", "/api/returns/RET-1001/audit"]) await reject(f.request(path, undefined, customer), 403);
    await reject(f.request("/api/returns/RET-1001/recommendations", {}, customer), 403);
  }
});

test("同依据重复保存、重复交接和重复处理不新增记录", async () => {
  const f = fixture();
  const rec = await f.request("/api/returns/RET-1004/recommendations", {});
  f.advance(1);
  assert.equal((await f.request("/api/returns/RET-1004/recommendations", {})).id, rec.id);
  const handoff = await assign(f);
  assert.equal((await assign(f)).id, handoff.id);
  await reject(assign(f, "RET-1004", "risk", "不同的处理事项"), 409, "OPEN_HANDOFF");
  assert.equal((await f.request("/api/handoffs")).length, 1);
  await f.request(`/api/handoffs/${handoff.id}/accept`, {}, "risk");
  await f.request(`/api/handoffs/${handoff.id}/accept`, {}, "risk");
  await f.request(`/api/handoffs/${handoff.id}/resolve`, { note: "已核对适用版本" }, "risk");
  await f.request(`/api/handoffs/${handoff.id}/resolve`, { note: "已核对适用版本" }, "risk");
  await reject(f.request(`/api/handoffs/${handoff.id}/resolve`, { note: "覆盖原来的说明" }, "risk"), 409, "ALREADY_RESOLVED");
  assert.equal((await f.request("/api/returns/RET-1004/audit", undefined, "manager")).length, 4);
});

test("拒绝非分派岗位、自我接手、绕过风险签核、非法字段与退款操作", async () => {
  const f = fixture();
  await reject(f.request("/api/returns/RET-1001/handoffs", { assignee_id: "risk", unresolved_items: "请核对资料" }, "inspector"), 403);
  await reject(assign(f, "RET-1001", "support"), 422, "INVALID_ASSIGNEE");
  await reject(assign(f, "RET-1001", "customer-a"), 422, "INVALID_ASSIGNEE");
  await reject(assign(f, "RET-1004", "manager"), 422, "RISK_REVIEW_REQUIRED");
  await reject(f.request("/api/returns/RET-1001/handoffs", { assignee_id: "risk", unresolved_items: "  " }), 422);
  await reject(f.request("/api/returns/RET-1001/handoffs", { assignee_id: "risk", unresolved_items: "核对资料", refund: true }), 422);
  await reject(f.request("/api/returns/RET-1001/refund", {}), 404);
  await reject(f.create().request("/api/evidence", undefined, { ...f.actor("customer-a"), role: "manager" }), 403);
  await reject(f.create().request("/api/returns", undefined, { id: "manager", token: "invalid" }), 401);
  assert.equal((await f.request("/api/handoffs")).length, 0);
  assert.equal((await f.request("/api/returns/RET-1004/audit", undefined, "risk")).length, 0);
});

test("时效、超时升级和重置：刷新不会重写旧快照", async () => {
  const f = fixture();
  assert.equal((await f.request("/api/returns/RET-1007")).assessment.snapshot_stale, true);
  assert.equal((await f.request("/api/returns/RET-1005")).assessment.source_unavailable, true);
  const first = await f.request("/api/returns/RET-1001");
  assert.equal(first.assessment.snapshot_stale, false);
  await assign(f);
  f.advance(5);
  assert.equal((await f.request("/api/handoffs"))[0].escalate_to, "manager");
  f.advance(8);
  f.reload();
  const old = await f.request("/api/returns/RET-1001");
  assert.equal(old.case.snapshot_at, first.case.snapshot_at);
  assert.equal(old.assessment.snapshot_stale, true);
  assert.equal(old.assessment.eligible_for_automatic_suggestion, false);
  await f.request("/api/demo/reset", {});
  assert.equal((await f.request("/api/handoffs")).length, 0);
  assert.equal((await f.request("/api/returns/RET-1004/audit", undefined, "risk")).length, 0);
  assert.equal((await f.request("/api/returns/RET-1001")).assessment.snapshot_stale, false);
});

test("禁用浏览器存储时，标签页内仍能完成协同与筛选", async () => {
  const unavailable = { getItem() { throw new Error("disabled"); }, setItem() { throw new Error("disabled"); } };
  const demo = context.GuiXuPagesDemoFactory(seed, { storage: unavailable });
  const actor = seed.accounts[0];
  assert.equal((await demo.request("/api/returns?q=RET-1001", undefined, actor)).length, 1);
  assert.ok((await demo.request("/api/returns?only_exceptions=true", undefined, actor)).every(item => item.assessment.needs_human));
  await demo.request("/api/returns/RET-1001/handoffs", { assignee_id: "inspector", unresolved_items: "请核对验收排期" }, actor);
  assert.equal((await demo.request("/api/handoffs", undefined, actor)).length, 1);
});
