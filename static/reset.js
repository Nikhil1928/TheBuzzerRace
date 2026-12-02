document.addEventListener('DOMContentLoaded', () => {
  const token = window.location.pathname.split("/").pop();
  const form = document.getElementById('reset-form');
  const button = document.getElementById('reset-button');
  const status = document.getElementById('reset-status');

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const password = document.getElementById('new-password').value;

    if (!password || password.length < 6) {
      status.textContent = "Password must be at least 6 characters.";
      status.style.color = "red";
      return;
    }

    button.disabled = true;
    try {
      const response = await fetch(`/reset_password/${encodeURIComponent(token)}`, {
        method: "POST",
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password })
      });
      let data = {};
      try { data = await response.json(); } catch (err) { /* non-JSON */ }
      status.textContent = data.message || "Something went wrong. Try again.";
      status.style.color = data.status === "success" ? "white" : "red";
      if (data.status === "success") {
        form.reset();
        return; // leave the button disabled; the link is used up
      }
    } catch (err) {
      status.textContent = "❌ Something went wrong. Try again.";
      status.style.color = "red";
    }
    button.disabled = false;
  });
});
