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

// Sofortsuche: nur die Antwort auf die letzte Eingabe zählt
$$("[data-live]").forEach((input) => {
  const box = document.querySelector("[data-results]");
  const original = input.value;
  let timer, request = 0;
  const hide = () => { box.hidden = true; };
  const run = async () => {
    const q = input.value.trim(), mine = ++request;
    if (!q || q === original) { hide(); return; }
    try {
      const response = await fetch("/search?q=" + encodeURIComponent(q));
      if (!response.ok || response.redirected || mine !== request) return;
      box.innerHTML = await response.text();
      box.hidden = false;
    } catch { hide(); }
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 150); });
  input.addEventListener("focus", () => { if (input.value !== original && box.innerHTML) box.hidden = false; });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") hide();
    if (e.key === "ArrowDown" && !box.hidden) { e.preventDefault(); box.querySelector("a")?.focus(); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search")) hide(); });
});

// Mehrfachauswahl in der Tabelle
$$("[data-bulk]").forEach((form) => {
  const bar = form.querySelector("[data-bulk-bar]"), all = form.querySelector("[data-all]");
  const boxes = () => $$("input[name=ids]", form);
  const update = () => {
    const count = boxes().filter((b) => b.checked).length;
    if (bar) { bar.hidden = !count; bar.querySelector("[data-count]").textContent = count + " Werkzeug" + (count === 1 ? "" : "e"); }
    all.checked = count > 0 && count === boxes().length;
    all.indeterminate = count > 0 && !all.checked;
  };
  all.addEventListener("change", () => { boxes().forEach((b) => { b.checked = all.checked; }); update(); });
  form.addEventListener("change", (e) => { if (e.target.name === "ids") update(); });
  form.addEventListener("keydown", (e) => {  // Enter löst den Knopf neben dem Feld aus, nicht den ersten
    const item = e.key === "Enter" && e.target.closest(".bulk-item");
    if (item) { e.preventDefault(); item.querySelector("button").click(); }
  });
  addEventListener("pageshow", update);
  update();
});

// Nachricht bearbeiten: Links zu WhatsApp und SMS mitziehen
$$("[data-message]").forEach((area) => area.addEventListener("input", () => {
  $$("[data-link]").forEach((a) => { a.href = a.dataset.link + encodeURIComponent(area.value); });
}));
$$("[data-copy], [data-copy-from]").forEach((button) => button.addEventListener("click", async () => {
  const text = button.dataset.copy || document.getElementById(button.dataset.copyFrom).value;
  const label = button.textContent;
  try { await navigator.clipboard.writeText(text); button.textContent = "Kopiert"; }
  catch { prompt("Hier kopieren:", text); }
  setTimeout(() => { button.textContent = label; }, 2000);
}));
$$("[data-print]").forEach((b) => b.addEventListener("click", () => print()));

// Enter im Feld „Werkzeug“ fügt hinzu, statt den Verleih zu speichern
$$("[data-enter]").forEach((input) => {
  const add = input.parentElement.querySelector("button");
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add.click(); } });
  // Auswahl aus der Vorschlagsliste direkt übernehmen
  input.addEventListener("input", (e) => {
    if ((e.inputType === "insertReplacementText" || !e.inputType) && input.value) add.click();
  });
});

// Aufklappmenüs schließen, wenn man woanders tippt
document.addEventListener("click", (e) => $$("details.menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; }));
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $$("details.menu[open]").forEach((m) => { m.open = false; }); });
