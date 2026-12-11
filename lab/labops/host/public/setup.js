const token = new URLSearchParams(window.location.search).get("token") || "";
const form = document.getElementById("setup-form");
const baseUrl = document.getElementById("provider-base-url");
const model = document.getElementById("model");
const reviewer = document.getElementById("reviewer-model");
const apiKey = document.getElementById("api-key");
const message = document.getElementById("setup-message");

async function loadStatus() {
  if (!token) {
    message.textContent = "缺少 setup token。请从站侧重新打开配置链接。";
    form.querySelectorAll("input, button").forEach((node) => (node.disabled = true));
    return;
  }
  const response = await fetch(`/api/setup/status?token=${encodeURIComponent(token)}`);
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) {
    message.textContent = "setup token 无效或已使用。";
    form.querySelectorAll("input, button").forEach((node) => (node.disabled = true));
    return;
  }
  baseUrl.value = data.provider_base_url || "https://opencode.ai/inference/go/openai/v1";
  model.value = data.model || "opencode-go/deepseek-v4.1-flash";
  reviewer.value = data.reviewer_model || "deepseek-v4.1-flash";
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  message.textContent = "";
  try {
    const response = await fetch("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        token,
        provider_base_url: baseUrl.value,
        model: model.value,
        reviewer_model: reviewer.value,
        api_key: apiKey.value,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) {
      message.textContent = data.error || `保存失败（${response.status}）`;
      return;
    }
    apiKey.value = "";
    message.textContent = "已保存，正在进入面板…";
    window.location.replace("/");
  } catch (error) {
    message.textContent = `保存失败：${error.message}`;
  }
});

loadStatus().catch((error) => {
  message.textContent = `读取配置失败：${error.message}`;
});
