// Light or dark: the visitor's saved choice, else the device setting. Runs before the page paints.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("kqv-theme"); } catch (e) {}
  var theme = saved === "light" || saved === "dark" ? saved
    : (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
  document.documentElement.setAttribute("data-theme", theme);
})();
