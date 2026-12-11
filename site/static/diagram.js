(function () {
  const el = document.getElementById("arch");
  if (!el || !window.mermaid) return;
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  mermaid.initialize({ startOnLoad: false, theme: dark ? "dark" : "neutral", securityLevel: "strict", flowchart: { useMaxWidth: true } });
  mermaid.run({ nodes: [el] }).catch(() => { el.classList.remove("mermaid"); });
})();
