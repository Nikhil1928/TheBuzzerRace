document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("register-form");
  const registerBtn = document.getElementById("registerBtn");
  const errorBox = document.getElementById("register-error");
  const warningBox = document.getElementById("username-warning");

  // Keep in step with contains_bad_word() in appbackend.py (the server has the final say).
  const BAD_WORDS_ANYWHERE = ["shit", "fuck", "bitch", "nigger", "nigga", "cunt", "retard",
    "whore", "slut", "pussy", "nazi"];
  const BAD_WORDS_WHOLE = ["ass", "fag", "dick", "gay", "rape", "kill"];
  const LEET = { '@': 'a', '4': 'a', '1': 'i', '!': 'i', '3': 'e', '0': 'o', '$': 's', '5': 's', '7': 't', '+': 't' };

  function variants(text) {
    const low = text.toLowerCase();
    const deLeet = low.split('').map(c => LEET[c] || c).join('');
    const alt = low.split('').map(c => (c === '1' || c === '!') ? 'l' : (LEET[c] || c)).join('');
    return [low, deLeet, alt, deLeet.replace(/i/g, 'l')];
  }

  function containsBadWord(username) {
    return variants(username).some(form =>
      BAD_WORDS_ANYWHERE.some(w => form.includes(w)) ||
      form.split(/[_\W]+/).filter(Boolean).some(p => BAD_WORDS_WHOLE.includes(p)));
  }

  function getCSRFToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  document.getElementById("register-username").addEventListener("input", e => {
    warningBox.textContent = containsBadWord(e.target.value.trim()) ? "🚫 This username contains inappropriate content." : "";
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = document.getElementById("register-username").value.trim();
    const password = document.getElementById("register-password").value;
    const email = document.getElementById("register-email").value.trim();
    const level = document.getElementById("register-level").value;

    if (!username || !password || !email || !level) {
      errorBox.textContent = "All fields are required.";
      return;
    }
    if (!/^[A-Za-z0-9_]{3,28}$/.test(username)) {
      errorBox.textContent = "Username must be 3–28 letters, numbers or underscores.";
      return;
    }
    if (password.length < 6) {
      errorBox.textContent = "Password must be at least 6 characters.";
      return;
    }
    if (containsBadWord(username)) {
      errorBox.textContent = "That username is inappropriate.";
      return;
    }

    registerBtn.disabled = true;
    errorBox.textContent = "";
    try {
      const res = await fetch("/register", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": getCSRFToken() },
        body: JSON.stringify({ username, password, email, level })
      });
      let data = {};
      try { data = await res.json(); } catch (err) { /* non-JSON */ }
      if (data.status === "success") {
        errorBox.textContent = "📧 Registration successful. Check your email (and spam folder) for the confirmation link.";
        form.reset();
      } else {
        errorBox.textContent = data.message || "Registration failed.";
      }
    } catch (err) {
      errorBox.textContent = "Couldn't reach the server. Please try again.";
    }
    registerBtn.disabled = false;
  });
});
