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
