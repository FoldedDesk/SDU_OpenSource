"use strict";
let registering = false;
const field = id => document.getElementById(id);
/** 输入注册开关，切换账号表单；不在客户端决定账号岗位。 */
function switchMode(value) {
  registering = value;
  field("login-tab").classList.toggle("active", !value); field("register-tab").classList.toggle("active", value);
  field("login-tab").setAttribute("aria-selected", String(!value)); field("register-tab").setAttribute("aria-selected", String(value));
  field("name-field").hidden = !value; field("display-name").required = value;
  field("password").autocomplete = value ? "new-password" : "current-password";
  field("auth-title").textContent = value ? "创建你的账号" : "欢迎回来";
  field("auth-description").textContent = value ? "使用独立账号访问你的退货记录和智能体对话。" : "登录后进入你的智能体工作台。";
  field("auth-submit").textContent = value ? "注册并进入工作台" : "登录工作台";
  field("auth-error").hidden = true;
}
field("login-tab").onclick = () => switchMode(false);
field("register-tab").onclick = () => switchMode(true);
field("auth-form").onsubmit = async event => {
  event.preventDefault(); field("auth-submit").disabled = true; field("auth-error").hidden = true;
  const body = { username: field("username").value, password: field("password").value };
  if (registering) body.name = field("display-name").value;
  try {
    const response = await fetch(`/api/auth/${registering ? "register" : "login"}`, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Requested-With": "guixu" }, body: JSON.stringify(body) });
    const result = await response.json();
    if (!response.ok || !result.ok) throw new Error(result.error?.msg || "操作失败，请重试");
    location.replace("./index.html");
  } catch (error) { field("auth-error").textContent = error.message; field("auth-error").hidden = false; }
  finally { field("auth-submit").disabled = false; }
};
fetch("/api/auth/session", { credentials: "same-origin" }).then(response => { if (response.ok) location.replace("./index.html"); }).catch(() => {});

/** 读取显式启用的角色体验账号，安全展示各自凭证；未启用时保留普通注册登录。 */
async function loadDemoAccounts() {
  try {
    const response = await fetch("/api/auth/demo-accounts", { credentials: "same-origin" });
    if (!response.ok) return;
    const payload = await response.json(), data = payload.data;
    if (!payload.ok || !data.enabled || !data.accounts.length) return;
    for (const account of data.accounts) {
      const card = document.createElement("article"), title = document.createElement("h3"), person = document.createElement("p"), credentials = document.createElement("dl"), button = document.createElement("button");
      card.className = "demo-account"; card.dataset.account = account.username;
      title.textContent = account.label; person.textContent = account.name;
      for (const [name, value] of [["用户名", account.username], ["密码", account.password]]) {
        const label = document.createElement("dt"), content = document.createElement("dd"); label.textContent = name; content.textContent = value; credentials.append(label, content);
      }
      button.className = "button secondary"; button.type = "button"; button.textContent = "填入登录";
      button.onclick = () => { switchMode(false); field("username").value = account.username; field("password").value = account.password; field("auth-form").scrollIntoView({ behavior: "smooth", block: "center" }); field("auth-submit").focus({ preventScroll: true }); };
      card.append(title, person, credentials, button); field("demo-account-list").append(card);
    }
    field("demo-accounts").hidden = false;
  } catch { /* 体验账号服务不可用时，已有账号仍可正常登录或注册。 */ }
}
loadDemoAccounts();
