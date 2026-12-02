document.addEventListener("DOMContentLoaded", () => {
  const loginForm = document.getElementById("login-form");
  const loginBtn = document.getElementById("loginBtn");
  const errorBox = document.getElementById("login-error");
  const loginScreen = document.getElementById("login-screen");
  const forgotScreen = document.getElementById("forgot-screen");
  const forgotForm = document.getElementById("forgot-form");
  const resetMessage = document.getElementById("reset-message");
  const sendResetBtn = document.getElementById("sendResetLink");

  function getCSRFToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  async function postJSON(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": getCSRFToken() },
      body: JSON.stringify(body)
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* non-JSON error page */ }
    return { ok: res.ok, data };
  }

  if (new URLSearchParams(window.location.search).get("confirmed") === "1") {
    errorBox.textContent = "✅ Email confirmed! You can now log in.";
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = document.getElementById("login-username").value.trim();
    const password = document.getElementById("login-password").value;
    if (!username || !password) {
      errorBox.textContent = "Username and password are required.";
      return;
    }
    loginBtn.disabled = true;
    errorBox.textContent = "";
    try {
      const { data } = await postJSON("/login", { username, password });
      if (data.status === "success") {
        window.location.href = "/game";
        return;
      }
      errorBox.textContent = data.message || "Login failed.";
    } catch (err) {
      errorBox.textContent = "Couldn't reach the server. Please try again.";
    }
    loginBtn.disabled = false;
  });

  document.getElementById("forgotLink").addEventListener("click", () => {
    loginScreen.classList.add("hidden");
    forgotScreen.classList.remove("hidden");
    resetMessage.textContent = "";
  });

  document.getElementById("backToLogin").addEventListener("click", () => {
    forgotScreen.classList.add("hidden");
    loginScreen.classList.remove("hidden");
  });

  forgotForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("reset-email").value.trim();
    if (!email) {
      resetMessage.textContent = "Please enter your email.";
      return;
    }
    sendResetBtn.disabled = true;
    try {
      const { data } = await postJSON("/request_reset", { email });
      resetMessage.textContent = data.message || "Something went wrong. Please try again.";
    } catch (err) {
      resetMessage.textContent = "Couldn't reach the server. Please try again.";
    }
    sendResetBtn.disabled = false;
  });
});
