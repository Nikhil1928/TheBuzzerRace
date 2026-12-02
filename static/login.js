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

  function say(box, text, kind) {
    box.textContent = text;
    box.className = "message" + (kind ? " is-" + kind : "");
  }

  function busy(button, isBusy, label) {
    if (isBusy) button.dataset.label = button.textContent;
    button.disabled = isBusy;
    button.textContent = isBusy ? label : (button.dataset.label || button.textContent);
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
    say(errorBox, "Email confirmed. You can log in now.", "ok");
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = document.getElementById("login-username").value.trim();
    const password = document.getElementById("login-password").value;
    if (!username || !password) {
      say(errorBox, "Enter your username and password.", "error");
      return;
    }
    busy(loginBtn, true, "Logging in…");
    say(errorBox, "");
    try {
      const { data } = await postJSON("/login", { username, password });
      if (data.status === "success") {
        window.location.href = "/game";
        return;
      }
      say(errorBox, data.message === "Invalid credentials" ? "That username and password don't match." : (data.message || "Login failed."), "error");
    } catch (err) {
      say(errorBox, "Couldn't reach the server. Check your connection and try again.", "error");
    }
    busy(loginBtn, false);
  });

  document.getElementById("forgotLink").addEventListener("click", () => {
    loginScreen.classList.add("hidden");
    forgotScreen.classList.remove("hidden");
    say(resetMessage, "");
    document.getElementById("reset-email").focus();
  });

  document.getElementById("backToLogin").addEventListener("click", () => {
    forgotScreen.classList.add("hidden");
    loginScreen.classList.remove("hidden");
  });

  forgotForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const email = document.getElementById("reset-email").value.trim();
    if (!email) {
      say(resetMessage, "Enter your email.", "error");
      return;
    }
    busy(sendResetBtn, true, "Sending…");
    try {
      const { ok, data } = await postJSON("/request_reset", { email });
      say(resetMessage, data.message || "Something went wrong. Try again.", ok ? "ok" : "error");
    } catch (err) {
      say(resetMessage, "Couldn't reach the server. Check your connection and try again.", "error");
    }
    busy(sendResetBtn, false);
  });
});
