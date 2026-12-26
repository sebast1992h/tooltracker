"use strict";
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

// Rückfragen und Schutz vor doppeltem Absenden
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (form.dataset.confirm && !confirm(form.dataset.confirm)) { event.preventDefault(); return; }
  if (form.method === "post") {
    if (form.dataset.sent) { event.preventDefault(); return; }
    form.dataset.sent = "1";
    try { sessionStorage.setItem("scroll", JSON.stringify([location.pathname, scrollY])); } catch {}
  }
});
addEventListener("pageshow", () => $$("form[data-sent]").forEach((f) => delete f.dataset.sent));

// Nach einer Aktion an dieselbe Stelle zurück
try {
  const [path, y] = JSON.parse(sessionStorage.getItem("scroll") || "[]");
  sessionStorage.removeItem("scroll");
  if (path === location.pathname) scrollTo(0, y);
} catch {}

$$("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest(".toast").remove()));
$$(".toast").forEach((t) => setTimeout(() => t.remove(), 12000));
$$("form[data-autosubmit] select").forEach((s) => s.addEventListener("change", () => s.form.requestSubmit()));
$$("[data-back]").forEach((a) => a.addEventListener("click", (e) => {
  if (history.length > 1) { e.preventDefault(); history.back(); }
}));

// Schnellwahl für Person
$$("[data-fill]").forEach((group) => {
  const input = document.getElementById(group.dataset.fill);
  const mark = () => $$(".chip", group).forEach((c) => c.setAttribute("aria-pressed", c.dataset.value === input.value));
  group.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (chip) { input.value = chip.dataset.value; mark(); }
  });
  input.addEventListener("input", mark);
  mark();
});

// Schnellwahl für die Dauer
const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
$$("[data-due]").forEach((group) => {
  const due = document.getElementById(group.dataset.due);
  const from = document.getElementById(group.dataset.from);
  const plus = (days) => { const d = new Date(from.value + "T12:00"); d.setDate(d.getDate() + days); return iso(d); };
  let days = null;
  const mark = () => $$(".chip", group).forEach((c) => {
    const hit = !!from.value && plus(+c.dataset.days) === due.value;
    if (hit) days = +c.dataset.days;
    c.setAttribute("aria-pressed", hit);
  });
  group.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (chip && from.value) { due.value = plus(+chip.dataset.days); mark(); }
  });
  due.addEventListener("input", () => { days = null; mark(); });
  from.addEventListener("input", () => { if (from.value && days) due.value = plus(days); mark(); });
  mark();
});

// Fotovorschau
$$("[data-photo]").forEach((input) => input.addEventListener("change", () => {
  const image = input.closest("form").querySelector("[data-preview]");
  if (input.files[0] && image) { image.src = URL.createObjectURL(input.files[0]); image.hidden = false; }
}));

// Verbindungstests
$$("[data-test]").forEach((button) => button.addEventListener("click", async () => {
  const out = document.getElementById("test-result");
  out.textContent = "Wird gesendet …";
  try {
    const data = await (await fetch(button.dataset.test, { method: "POST" })).json();
    out.textContent = data.message;
  } catch { out.textContent = "Der Server hat nicht geantwortet."; }
}));
