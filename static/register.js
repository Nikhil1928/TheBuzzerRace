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

  function say(text, kind) {
    errorBox.textContent = text;
    errorBox.className = "message" + (kind ? " is-" + kind : "");
  }

  function getCSRFToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
  }

  document.getElementById("register-username").addEventListener("input", e => {
    warningBox.textContent = containsBadWord(e.target.value.trim()) ? "Please choose a different username." : "";
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const username = document.getElementById("register-username").value.trim();
    const password = document.getElementById("register-password").value;
    const email = document.getElementById("register-email").value.trim();
    const level = document.getElementById("register-level").value;

    if (!username || !password || !email || !level) {
      say("Fill in every field.", "error");
      return;
    }
    if (!/^[A-Za-z0-9_]{3,28}$/.test(username)) {
      say("Usernames are 3–28 letters, numbers or underscores.", "error");
      return;
    }
    if (password.length < 6) {
      say("Use at least 6 characters for your password.", "error");
      return;
    }
    if (containsBadWord(username)) {
      say("Please choose a different username.", "error");
      return;
    }

    registerBtn.disabled = true;
    registerBtn.textContent = "Creating account…";
    say("");
    try {
      const res = await fetch("/register", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": getCSRFToken() },
        body: JSON.stringify({ username, password, email, level })
      });
      let data = {};
      try { data = await res.json(); } catch (err) { /* non-JSON */ }
      if (data.status === "success") {
        say(data.message || "Account created. Check your email (and spam folder) for the confirmation link.",
            data.email_sent === false ? "error" : "ok");
        form.reset();
      } else {
        say(data.message || "Registration failed.", "error");
      }
    } catch (err) {
      say("Couldn't reach the server. Check your connection and try again.", "error");
    }
    registerBtn.disabled = false;
    registerBtn.textContent = "Create account";
  });
});
