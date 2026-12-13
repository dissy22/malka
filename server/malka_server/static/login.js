(() => {
  const stored = localStorage.getItem("malka-theme");
  if (stored === "light" || stored === "dark") {
    document.documentElement.dataset.theme = stored;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", stored === "light" ? "#f6f8fa" : "#0d1117");
  }
})();
