// Runs before the page is drawn, so the wrong colours never flash. Black is the normal look.
(() => {
  let t = "dark";
  try { t = localStorage.getItem("theme") || t; } catch { /* private window */ }
  document.documentElement.dataset.theme = t === "light" ? "light" : "dark";
})();
