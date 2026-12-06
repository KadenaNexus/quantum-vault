// The technical note is light by default. The button switches to dark and remembers the choice
// for this page only.
(function () {
  var button = document.getElementById("theme"), root = document.documentElement, saved = null;
  try { saved = localStorage.getItem("kqv-note-theme"); } catch (e) {}
  if (saved === "dark") root.setAttribute("data-theme", "dark");
  function show() { button.textContent = root.getAttribute("data-theme") === "dark" ? "Light mode" : "Dark mode"; }
  button.addEventListener("click", function () {
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("kqv-note-theme", next); } catch (e) {}
    show();
  });
  show();
})();
