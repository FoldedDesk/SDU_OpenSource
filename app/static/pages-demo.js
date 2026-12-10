"use strict";
// GitHub Pages 的合成系统回放；真实 FastAPI 页面不加载此文件。
(() => {
  const copy = value => JSON.parse(JSON.stringify(value));
  const staff = ["support", "inspector", "manager", "engineer", "risk", "supervisor"];
  const publicAccount = ({ token, ...account }) => account;
  const pick = (value, keys) => Object.fromEntries(keys.map(key => [key, value[key]]));
  const fail = (status, code, message) => { const error = new Error(message); Object.assign(error, { status, code }); throw error; };

  /** 输入新建合成库导出的样本与存储/时钟，返回浏览器回放接口；不连接真实业务系统。 */
  function create(seed, options = {}) {
    const now = options.now || (() => Date.now());
    let storage = options.storage;
    if (!Object.hasOwn(options, "storage")) {
      try { storage = globalThis.localStorage; } catch { storage = null; }
    }
    const key = `guixu-pages-v1:${seed.version}`;
    const id = prefix => `${prefix}-${globalThis.crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;
    const at = () => new Date(now()).toISOString();
    let memory;

    // 首次体验移动合成时间轴，保留各节点间隔；刷新不会把旧快照变成新资料。
    function fresh() {
      const offset = now() - Date.parse(seed.built_at);
      const shift = value => {
        if (Array.isArray(value)) return value.map(shift);
        if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([name, v]) => [name, shift(v)]));
        return typeof value === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:/.test(value) ? new Date(Date.parse(value) + offset).toISOString() : value;
      };
      return { version: seed.version, cases: shift(seed.cases), recommendations: [], handoffs: [], audits: [] };
    }
    function read() {
      try {
        const saved = JSON.parse(storage?.getItem(key) || "null");
        if (saved?.version === seed.version && ["cases", "recommendations", "handoffs", "audits"].every(name => Array.isArray(saved[name]))) memory = saved;
      } catch { /* 存储被禁用时，本次标签页仍可完成演示。 */ }
      return memory || (memory = fresh());
    }
    function save(data) {
      memory = data;
      try { storage?.setItem(key, JSON.stringify(data)); } catch { /* 存储配额不足时保留本标签页状态。 */ }
    }
    save(read());

    const requireRole = (actor, roles = staff) => { if (!roles.includes(actor.role)) fail(403, "FORBIDDEN", "当前岗位无权执行此操作"); };
    function bodyFields(body, schema) {
      if (!body || Array.isArray(body) || typeof body !== "object" || Object.keys(body).some(name => !Object.hasOwn(schema, name))) fail(422, "INVALID_INPUT", "请求包含不支持的字段");
      return Object.fromEntries(Object.entries(schema).map(([name, [min, max]]) => {
        const value = body[name];
        if (typeof value !== "string" || value.trim().length < min || value.trim().length > max) fail(422, "INVALID_INPUT", "请填写有效的接手人或处理说明");
        return [name, value.trim()];
      }));
    }
    function detail(data, caseId, actor) {
      const source = data.cases.find(item => item.case.id === caseId && (actor.role !== "customer" || item.case.customer_id === actor.id));
      if (!source) fail(404, "NOT_FOUND", "未找到可访问的退货单");
      const item = copy(source), result = item.assessment;
      // 样本事实保持只读，时效随体验时间继续计算。
      if (now() - Date.parse(item.case.snapshot_at) > seed.pilot.snapshot_max_age_hours * 3600000 && !result.snapshot_stale) {
        result.snapshot_stale = true;
        result.reasons.push({ code: "STALE_SNAPSHOT", message: "快照超过更新周期，待刷新；不能承诺实时进度", pending_fields: ["最后同步时间"], suggested_owner_id: "engineer" });
        result.evidence_refs = [...new Set([...result.evidence_refs, "ecommerce-returns-f34", "ecommerce-returns-f35"])].sort();
        if (!result.needs_human) result.explanation += " 该单需要人工核对，暂不承诺退款时间或处理结果。";
        result.needs_human = true;
        result.eligible_for_automatic_suggestion = false;
      }
      if (result.wait_hours !== null && !item.case.events.inspected) result.wait_hours = Math.round((now() - Date.parse(item.case.events.received)) / 36000) / 100;
      if (actor.role !== "customer") return item;
      return { case: pick(item.case, ["id", "order_id", "product", "category", "snapshot_at"]), assessment: pick(result, ["stage", "explanation", "timeline", "needs_human", "snapshot_stale", "source_unavailable", "snapshot_at", "completion"]) };
    }
    function list(data, actor, query = "", exceptions = false) {
      return data.cases.filter(item => actor.role !== "customer" || item.case.customer_id === actor.id)
        .map(item => detail(data, item.case.id, actor))
        .filter(item => JSON.stringify(item.case).toLowerCase().includes(query.toLowerCase()) && (!exceptions || item.assessment.needs_human));
    }
    function audit(data, caseId, actor, action, payload) {
      data.audits.push({ id: data.audits.length + 1, case_id: caseId, actor_id: actor.id, action, payload: copy(payload), created_at: at() });
    }
    function recommend(data, caseId, actor) {
      requireRole(actor);
      const item = detail(data, caseId, actor);
      const fingerprint = JSON.stringify([item.case, item.packages, item.assessment.reasons.map(reason => reason.code)]);
      const existing = data.recommendations.find(rec => rec.fingerprint === fingerprint);
      if (existing) return existing.record;
      const record = { id: id("REC"), case_id: caseId, created_at: at(), created_by: actor.id, result: item.assessment, original_records: { case: item.case, packages: item.packages }, evidence: copy(seed.evidence.filter(fact => item.assessment.evidence_refs.includes(fact.id))), human_modifications: [], signatory: null };
      data.recommendations.push({ fingerprint, record });
      audit(data, caseId, actor, "recommendation.created", record);
      return record;
    }
    function handoffView(row) {
      const overdue = row.status === "pending" && now() - Date.parse(row.created_at) > seed.pilot.handoff_sla_hours * 3600000;
      return { ...copy(row), overdue, escalate_to: overdue ? "manager" : null, sender_task_complete: row.accepted_at !== null, assignee: publicAccount(seed.accounts.find(account => account.id === row.assignee_id)) };
    }
    function execute(path, body, suppliedActor) {
      const url = new URL(path, "https://demo.invalid"), route = url.pathname;
      const write = body !== undefined;
      if (route === "/api/demo/accounts" && !write) return { notice: "公开合成身份，仅用于浏览器系统回放", accounts: copy(seed.accounts) };
      if (route === "/api/health" && !write) return { status: "ok", mode: "browser-local-synthetic-demo" };
      const actor = seed.accounts.find(account => account.id === suppliedActor?.id && account.token === suppliedActor?.token);
      if (!actor) fail(401, "UNAUTHENTICATED", "请选择公开演示身份");
      if (actor.role !== "customer") requireRole(actor);
      // 事务在克隆状态中进行，失败请求不留下建议或半条待办。
      const data = copy(read());
      let result;
      if (route === "/api/demo/reset" && write) {
        bodyFields(body, {}); save(fresh()); return { reset: true };
      }
      if (route === "/api/me" && !write) return publicAccount(actor);
      if (route === "/api/evidence" && !write) { requireRole(actor); return copy(seed.evidence); }
      if (route === "/api/returns" && !write) return list(data, actor, url.searchParams.get("q") || "", url.searchParams.get("only_exceptions") === "true");
      if (route === "/api/dashboard" && !write) {
        const items = list(data, actor);
        return { total: items.length, needs_human: items.filter(item => item.assessment.needs_human).length, waiting_inspection: items.filter(item => item.assessment.stage === "waiting_inspection").length, refunded: items.filter(item => item.assessment.stage === "refunded").length, observed_at: at(), sample_type: "浏览器合成回放样本，不代表业务验收", metric_definition: "分母为当前身份可见的唯一售后单；包裹多对多不重复计数。" };
      }
      const caseRoute = route.match(/^\/api\/returns\/([^/]+)(?:\/(recommendations|handoffs|audit))?$/);
      const handoffRoute = route.match(/^\/api\/handoffs\/([^/]+)\/(accept|resolve)$/);
      if (caseRoute) {
        const [, caseId, action] = caseRoute;
        if (!action && !write) return detail(data, caseId, actor);
        if (action === "audit" && !write) { requireRole(actor, ["manager", "risk"]); detail(data, caseId, actor); return data.audits.filter(row => row.case_id === caseId); }
        if (action === "recommendations" && write) { bodyFields(body, {}); result = recommend(data, caseId, actor); }
        if (action === "handoffs" && write) {
          requireRole(actor, ["support", "manager", "supervisor"]);
          const input = bodyFields(body, { assignee_id: [1, 60], unresolved_items: [2, 1000] });
          const item = detail(data, caseId, actor);
          const assignee = seed.accounts.find(account => account.id === input.assignee_id);
          if (!assignee || !staff.includes(assignee.role) || assignee.id === actor.id) fail(422, "INVALID_ASSIGNEE", "请选择其他已授权内部人员作为接手人");
          if (item.assessment.reasons.some(reason => ["RULE_CONFLICT", "RULE_NOT_EFFECTIVE"].includes(reason.code)) && assignee.role !== "risk") fail(422, "RISK_REVIEW_REQUIRED", "规则冲突必须分派给交易风险专员");
          const existing = data.handoffs.find(row => row.case_id === caseId && ["pending", "accepted"].includes(row.status));
          if (existing) {
            if (existing.assignee_id !== assignee.id || existing.context.unresolved_items !== input.unresolved_items) fail(409, "OPEN_HANDOFF", "该单已有未完成交接，请先由接手人处理");
            return handoffView(existing);
          }
          const rec = recommend(data, caseId, actor);
          const context = { source_version: item.case.source_version, rule_versions: item.case.rule_versions, processing_state: item.assessment.stage, unresolved_items: input.unresolved_items, trigger_reasons: item.assessment.reasons, evidence_refs: item.assessment.evidence_refs, human_modifications: [], signatory: null };
          const row = { id: id("HOF"), case_id: caseId, recommendation_id: rec.id, sender_id: actor.id, assignee_id: assignee.id, status: "pending", context, created_at: at(), accepted_at: null, resolved_at: null };
          data.handoffs.unshift(row);
          audit(data, caseId, actor, "handoff.created", { id: row.id, assignee_id: assignee.id, ...context });
          result = handoffView(row);
        }
      }
      if (route === "/api/handoffs" && !write) { requireRole(actor); return data.handoffs.map(handoffView); }
      if (handoffRoute && write) {
        requireRole(actor);
        const [, handoffId, action] = handoffRoute;
        const input = bodyFields(body, action === "resolve" ? { note: [2, 1000] } : {});
        const row = data.handoffs.find(item => item.id === handoffId);
        if (!row) fail(404, "NOT_FOUND", "未找到交接记录");
        if (row.assignee_id !== actor.id) fail(403, "ASSIGNEE_ONLY", "只有指定接手人能确认或完成该交接");
        const expected = action === "accept" ? "pending" : "accepted", target = action === "accept" ? "accepted" : "resolved";
        if (row.status === target) {
          if (action === "resolve" && row.context.human_modifications.at(-1).note !== input.note) fail(409, "ALREADY_RESOLVED", "该交接已有处理记录，不能覆盖原人工备注");
          return handoffView(row);
        }
        if (row.status !== expected) fail(409, "INVALID_TRANSITION", "请按待确认 → 已接手 → 已处理的顺序操作");
        const changedAt = at();
        row.status = target;
        row.accepted_at ||= changedAt;
        if (action === "resolve") { row.resolved_at = changedAt; row.context.human_modifications.push({ actor_id: actor.id, note: input.note, at: changedAt }); }
        row.context.signatory = actor.id;
        audit(data, row.case_id, actor, `handoff.${target}`, { id: row.id, source_version: row.context.source_version, signatory: actor.id, note: input.note || null, at: changedAt });
        result = handoffView(row);
      }
      if (result === undefined) fail(404, "NOT_FOUND", "未提供此演示操作");
      save(data);
      return copy(result);
    }
    return { request: async (path, body, actor) => {
      // HTTPS 浏览器支持时，在同源多个标签之间串行写入，防止重复交接。
      const operation = () => execute(path, body, actor);
      return body !== undefined && globalThis.navigator?.locks ? globalThis.navigator.locks.request(key, operation) : operation();
    } };
  }
  globalThis.GuiXuPagesDemoFactory = create;
  if (globalThis.__GUIXU_PAGES_DATA__) globalThis.GuiXuPagesDemo = create(globalThis.__GUIXU_PAGES_DATA__);
})();
