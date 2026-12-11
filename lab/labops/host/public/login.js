const form = document.getElementById("login-form");
const input = document.getElementById("token");
const error = document.getElementById("login-error");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.textContent = "";
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: input.value }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.ok) {
      error.textContent = response.status === 429 ? "尝试过多，稍后再试。" : "令牌不正确。";
      input.select();
      return;
    }
    window.location.replace("/");
  } catch (failure) {
    error.textContent = `登录失败：${failure.message}`;
  }
});
