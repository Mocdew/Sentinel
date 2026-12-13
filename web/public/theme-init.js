// Pulse anti-flash, loaded by index.html before the stylesheet: the first paint uses the saved theme.
(function () {
  try {
    var p = localStorage.getItem("ds-theme") || "dark";
    var d = p === "system" ? matchMedia("(prefers-color-scheme: dark)").matches : p === "dark";
    document.documentElement.dataset.theme = d ? "dark" : "light";
  } catch (e) {
    document.documentElement.dataset.theme = "dark";
  }
})();
