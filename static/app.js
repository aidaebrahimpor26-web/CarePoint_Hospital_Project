// Small progressive-enhancement helpers for the CarePoint demo.
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll('form[action*="/cancel/"]').forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm("Cancel this appointment request?")) event.preventDefault();
    });
  });
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", () => {
      const button = form.querySelector('button[type="submit"], button:not([type])');
      if (button && !form.querySelector('input[type="file"]')) {
        button.dataset.originalText = button.textContent;
        button.textContent = "Please wait…";
        button.disabled = true;
      }
    });
  });
});
