const REPO = "marcogobbo/CV";
const BASE = "main";
const BRANCH = "cv-edit";
const ITERATIONS = 1_000_000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const FIELDS = {
  presentations: [
    { name: "type", label: "Type", options: { talk: "Talk", poster: "Poster" } },
    { name: "event", label: "Event" },
    { name: "city", label: "City", pair: true }, { name: "country", label: "Country", pair: true },
    { name: "start", label: "First day", type: "date", pair: true }, { name: "end", label: "Last day", type: "date", pair: true },
  ],
  awards: [
    { name: "title", label: "Award" },
    { name: "event", label: "Event or institution" },
    { name: "city", label: "City", pair: true }, { name: "country", label: "Country", pair: true },
    { name: "date", label: "Date", type: "date", pair: true }, { name: "prize", label: "Prize (optional)", optional: true, pair: true },
  ],
};
const NOUN = { presentations: "presentation", awards: "award" };

const $ = (selector) => document.querySelector(selector);
let token = null;
let data = {};        // { presentations: [...], awards: [...] }
let shas = {};        // file versions the data was loaded from
let changed = new Set();
let tab = "presentations";
let editing = null;   // the entry being edited, or null for a new one

// ---------- password: AES-GCM with a PBKDF2 key ----------

const toBase64 = (bytes) => btoa(Array.from(new Uint8Array(bytes), (b) => String.fromCharCode(b)).join(""));
const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

async function deriveKey(password, salt, iterations) {
  const material = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, material,
    { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

async function encrypt(text, password) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const key = await deriveKey(password, salt, ITERATIONS);
  const box = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, new TextEncoder().encode(text));
  return { iterations: ITERATIONS, salt: toBase64(salt), iv: toBase64(iv), data: toBase64(box) };
}

async function decrypt(box, password) {
  const key = await deriveKey(password, fromBase64(box.salt), box.iterations);
  return new TextDecoder().decode(
    await crypto.subtle.decrypt({ name: "AES-GCM", iv: fromBase64(box.iv) }, key, fromBase64(box.data)));
}

// ---------- GitHub ----------

async function github(path, { method = "GET", body, missingOk = false } = {}) {
  const response = await fetch(`https://api.github.com/repos/${REPO}${path}`, {
    method,
    cache: "no-store",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json" },
    body: body && JSON.stringify(body),
  });
  if (response.status === 404 && missingOk) return null;
  if (!response.ok) {
    const detail = (await response.json().catch(() => ({}))).message || response.statusText;
    if (response.status === 401) throw new Error("GitHub refused the token. It may have expired: set a new one below the password box.");
    throw new Error(`GitHub: ${detail} (${response.status})`);
  }
  return response.status === 204 ? null : response.json();
}

const openPull = async () =>
  (await github(`/pulls?state=open&base=${BASE}&head=${REPO.split("/")[0]}:${BRANCH}`))[0];

const readFile = (name, ref) => github(`/contents/data/${name}.json?ref=${ref}`);

async function loadData() {
  const ref = (await openPull()) ? BRANCH : BASE;
  for (const name of Object.keys(FIELDS)) {
    const file = await readFile(name, ref);
    data[name] = JSON.parse(new TextDecoder().decode(fromBase64(file.content.replace(/\s/g, ""))));
    shas[name] = file.sha;
  }
  changed.clear();
}

async function saveData() {
  const pull = await openPull();
  const source = pull ? BRANCH : BASE;
  for (const name of changed) {
    if ((await readFile(name, source)).sha !== shas[name]) {
      throw new Error("The data changed on GitHub since you opened this page. Reload and enter your change again.");
    }
  }
  const parent = (await github(`/git/ref/heads/${source}`)).object.sha;
  const tree = await github("/git/trees", { method: "POST", body: {
    base_tree: (await github(`/git/commits/${parent}`)).tree.sha,
    tree: [...changed].map((name) => ({
      path: `data/${name}.json`, mode: "100644", type: "blob",
      content: JSON.stringify(data[name], null, 2) + "\n",
    })),
  } });
  const message = `Update ${[...changed].join(" and ")}`;
  const commit = await github("/git/commits", { method: "POST", body: { message, tree: tree.sha, parents: [parent] } });
  if (pull || (await github(`/git/ref/heads/${BRANCH}`, { missingOk: true }))) {
    // Without an open PR the branch is a leftover from a finished one, so it restarts from main.
    await github(`/git/refs/heads/${BRANCH}`, { method: "PATCH", body: { sha: commit.sha, force: !pull } });
  } else {
    await github("/git/refs", { method: "POST", body: { ref: `refs/heads/${BRANCH}`, sha: commit.sha } });
  }
  const result = pull || (await github("/pulls", { method: "POST", body: {
    title: message, head: BRANCH, base: BASE, body: "Sent from the CV editor." } }));
  for (const file of await github(`/contents/data?ref=${commit.sha}`)) {
    const name = file.name.replace(".json", "");
    if (name in shas) shas[name] = file.sha;
  }
  changed.clear();
  return result.html_url;
}

// ---------- editor ----------

function element(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function say(target, text, isError = false, link) {
  const box = $(target);
  box.className = isError ? "status error" : "status";
  box.replaceChildren(text);
  if (link) box.append(" ", element("a", { href: link, textContent: "Open it on GitHub", target: "_blank", rel: "noopener" }));
}

function dateRange(start, end) {
  const [y1, m1, d1] = start.split("-").map(Number);
  const [y2, m2, d2] = end.split("-").map(Number);
  const left = `${MONTHS[m1 - 1]} ${d1}`, right = `${MONTHS[m2 - 1]} ${d2}`;
  if (start === end) return `${left}, ${y1}`;
  if (y1 !== y2) return `${left}, ${y1} - ${right}, ${y2}`;
  if (m1 !== m2) return `${left} - ${right}, ${y1}`;
  return `${left}-${d2}, ${y1}`;
}

function readForm() {
  const values = Object.fromEntries([...new FormData($("#entry"))].map(([k, v]) => [k, v.trim()]));
  if (tab === "presentations" && values.start && !values.end) values.end = values.start;
  return values;
}

// The type menu always has a value, so it does not count as something typed.
const formHasText = () => Object.entries(readForm()).some(([name, value]) => name !== "type" && value);

function buildForm(entry = null) {
  editing = entry;
  const form = $("#entry");
  form.replaceChildren();
  let pair = null;
  for (const field of FIELDS[tab]) {
    const input = field.options
      ? element("select", {}, ...Object.entries(field.options).map(([value, text]) => new Option(text, value)))
      : element("input", { type: field.type || "text" });
    input.name = field.name;
    input.required = !field.optional && field.name !== "end";
    if (entry) input.value = entry[field.name] || "";
    const label = element("label", {}, field.label, input);
    if (field.pair) {
      if (!pair) form.append((pair = element("div", { className: "pair" })));
      pair.append(label);
      if (pair.children.length === 2) pair = null;
    } else form.append(label);
  }
  const actions = element("div", { className: "actions" }, element("button", { textContent: entry ? "Update" : "Add" }));
  if (entry) actions.append(element("button", { type: "button", textContent: "Cancel", onclick: () => { buildForm(); render(); } }));
  form.append(actions);
  $("#form-title").textContent = `${entry ? "Edit" : "New"} ${NOUN[tab]}`;
}

function describe(entry) {
  const text = element("span");
  if (tab === "presentations") {
    const dates = entry.start && entry.end ? dateRange(entry.start, entry.end) : "dates";
    text.append(element("em", { textContent: entry.event || "Event" }), `, ${entry.city || "City"}, ${entry.country || "Country"}, ${dates}.`);
  } else {
    text.append(element("strong", { textContent: entry.title || "Award" }), `, ${entry.event || "Event"}, ${entry.city || "City"}, ${entry.country || "Country"}, ${entry.date ? dateRange(entry.date, entry.date) : "date"}.`);
    if (entry.prize) text.append(` Prize: ${entry.prize}.`);
  }
  return text;
}

function render() {
  const day = tab === "presentations" ? "start" : "date";
  const rows = data[tab].filter((e) => e !== editing).map((entry) => ({ entry }));
  if (editing || formHasText()) rows.push({ entry: readForm(), draft: true });
  rows.sort((a, b) => (b.entry[day] || "9999").localeCompare(a.entry[day] || "9999"));
  const groups = tab === "presentations" ? { Talks: "talk", Posters: "poster" } : { Awards: null };
  $("#preview").replaceChildren();
  for (const [heading, type] of Object.entries(groups)) {
    const chosen = rows.filter((r) => !type || r.entry.type === type);
    if (!chosen.length) continue;
    const list = element("ol");
    chosen.forEach(({ entry, draft }, index) => {
      const item = element("li", { className: draft ? "draft" : "" },
        element("strong", { textContent: type ? `${chosen.length - index}.` : "" }), describe(entry));
      if (!draft) {
        item.append(element("span", { className: "row-actions" },
          element("button", { textContent: "Edit", onclick: () => { buildForm(entry); render(); $("#entry").elements[0].focus(); } }),
          element("button", { textContent: "Delete", onclick: () => remove(entry) })));
      }
      list.append(item);
    });
    $("#preview").append(element("h3", { textContent: heading }), list);
  }
  $("#save").disabled = !changed.size && !formHasText();
}

function remove(entry) {
  if (!confirm(`Delete "${entry.title || entry.event}"?`)) return;
  data[tab] = data[tab].filter((e) => e !== entry);
  changed.add(tab);
  render();
}

// Moves the form's entry into the list. Returns false if the form is not valid.
function commitForm() {
  const form = $("#entry");
  const values = readForm();
  if (form.elements.end) {
    form.elements.end.setCustomValidity(values.end < values.start ? "The last day is before the first day." : "");
  }
  for (const input of form.querySelectorAll("input")) input.value = input.value.trim();
  if (!form.reportValidity()) return false;
  if (!values.prize) delete values.prize;
  if (editing) data[tab][data[tab].indexOf(editing)] = values;
  else data[tab].push(values);
  const day = tab === "presentations" ? "start" : "date";
  data[tab].sort((a, b) => b[day].localeCompare(a[day]));
  changed.add(tab);
  buildForm();
  render();
  return true;
}

$("#entry").addEventListener("input", () => {
  $("#entry").elements.end?.setCustomValidity("");
  render();
});
$("#entry").addEventListener("submit", (event) => { event.preventDefault(); commitForm(); });

for (const button of document.querySelectorAll("nav button")) {
  button.addEventListener("click", () => {
    if (formHasText() && !confirm("Discard what is in the form?")) return;
    tab = button.dataset.tab;
    document.querySelectorAll("nav button").forEach((b) => b.setAttribute("aria-pressed", b === button));
    buildForm();
    render();
  });
}

$("#save").addEventListener("click", async () => {
  if (formHasText() && !commitForm()) return;
  $("#editor").inert = true;
  say("#status", "Saving…");
  try {
    const link = await saveData();
    say("#status", "Saved. GitHub is now building the PDF in the pull request.", false, link);
  } catch (error) {
    say("#status", error.message, true);
  }
  $("#editor").inert = false;
  render();
});

window.addEventListener("beforeunload", (event) => {
  if (token && !$("#editor").hidden && (changed.size || formHasText())) event.preventDefault();
});

// ---------- unlocking ----------

async function openEditor() {
  await loadData();
  $("#gate").hidden = true;
  $("#editor").hidden = false;
  buildForm();
  render();
}

$("#unlock").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  say("#gate-status", "Unlocking…");
  try {
    const response = await fetch("access.json", { cache: "no-store" });
    if (!response.ok) throw new Error("No password is set yet. Use “Set or change the password”.");
    const box = await response.json();
    try {
      token = await decrypt(box, form.password.value);
    } catch {
      throw new Error("Wrong password.");
    }
    form.password.value = "";
    await openEditor();
  } catch (error) {
    token = null;
    say("#gate-status", error.message, true);
  }
});

$("#setup").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  if (form.password.value !== form.repeat.value) return say("#gate-status", "The two passwords differ.", true);
  say("#gate-status", "Checking the token and encrypting…");
  try {
    token = form.token.value.trim();
    await github("/pulls?per_page=1");
    const content = JSON.stringify(await encrypt(token, form.password.value), null, 2) + "\n";
    const old = await github(`/contents/docs/access.json?ref=${BASE}`, { missingOk: true });
    await github("/contents/docs/access.json", { method: "PUT", body: {
      message: "Set editor password", branch: BASE, content: btoa(content), ...(old && { sha: old.sha }) } });
    form.reset();
    await openEditor();
    say("#status", "Password set. It works for the next visit once GitHub Pages has republished, usually about a minute.");
  } catch (error) {
    token = null;
    say("#gate-status", error.message, true);
  }
});
