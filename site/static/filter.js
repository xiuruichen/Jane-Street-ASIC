(function () {
  const box = document.getElementById("pfilter"), table = document.getElementById("ptable");
  if (!box || !table) return;
  const rows = [...table.querySelectorAll("tbody tr")];
  box.addEventListener("input", () => {
    const q = box.value.trim().toLowerCase();
    rows.forEach((r) => { r.hidden = q && !r.textContent.toLowerCase().includes(q); });
  });
})();
