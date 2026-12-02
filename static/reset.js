document.addEventListener('DOMContentLoaded', () => {
  const token = window.location.pathname.split("/").pop();
  const form = document.getElementById('reset-form');
  const button = document.getElementById('reset-button');
  const status = document.getElementById('reset-status');

  function say(text, kind) {
    status.textContent = text;
    status.className = 'message' + (kind ? ' is-' + kind : '');
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const password = document.getElementById('new-password').value;
    if (!password || password.length < 6) {
      say("Use at least 6 characters.", 'error');
      return;
    }

    button.disabled = true;
    button.textContent = 'Saving…';
    try {
      const response = await fetch(`/reset_password/${encodeURIComponent(token)}`, {
        method: "POST",
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password })
      });
      let data = {};
      try { data = await response.json(); } catch (err) { /* non-JSON */ }
      if (data.status === "success") {
        say(data.message, 'ok');
        form.reset();
        button.textContent = 'Saved';
        return; // the link is used up
      }
      say(data.message || "Something went wrong. Try again.", 'error');
    } catch (err) {
      say("Couldn't reach the server. Check your connection and try again.", 'error');
    }
    button.disabled = false;
    button.textContent = 'Save new password';
  });
});
