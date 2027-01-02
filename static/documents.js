// Documents an agent shows in chat, or was given. Each opens in a window and can be downloaded.
const docEnding = (name) => name.split(".").pop().toLowerCase();
const docKind = (name) =>
  ({ md: "Document", txt: "Text", csv: "Table", tsv: "Table", svg: "Drawing", html: "Page", pdf: "PDF", docx: "Word", xlsx: "Excel", pptx: "PowerPoint", odt: "Document", ods: "Spreadsheet", odp: "Slides", rtf: "Document", epub: "Book", eml: "Mail", ipynb: "Notebook", zip: "Archive", tar: "Archive", gz: "Archive", tgz: "Archive", db: "Database", sqlite: "Database", sqlite3: "Database" })[docEnding(name)] ||
  (/^(mp4|m4v|mov|avi|webm|mkv)$/.test(docEnding(name)) ? "Video" : /^(mp3|wav|ogg|m4a|flac)$/.test(docEnding(name)) ? "Sound" : docEnding(name).toUpperCase());
const docSize = (n) => (n < 1000 ? `${n} bytes` : n < 1e6 ? `${Math.round(n / 1000)} KB` : `${(n / 1e6).toFixed(1)} MB`);
const docCard = (slot, d) =>
  `<button type="button" class="doc" data-doc="${slot}/${d.id}">${docEnding(d.name) === "svg" ? `<img class="drawing" alt="" data-drawing="${slot}/${d.id}">` : ""}<span>${icon("page")}<span><strong>${esc(d.name)}</strong><small>${docKind(d.name)}, ${docSize(d.size)}</small></span></span></button>`;
const docRow = (slot, list) => (list?.length ? `<div class="docs">${list.map((d) => docCard(slot, d)).join("")}</div>` : "");
// As a picture a drawing cannot run anything or load anything.
const svgUrl = (text) => "data:image/svg+xml;charset=utf-8," + encodeURIComponent(text);
const drawings = new Map();
function showDrawings(root) {
  for (const img of root.querySelectorAll("[data-drawing]:not([src])")) {
    const key = img.dataset.drawing,
      [slot, id] = key.split("/");
    if (!drawings.has(key)) drawings.set(key, api(slot + "/documents", { command: "view", id: +id }).then((d) => svgUrl(d.text)));
    drawings.get(key).then(
      (url) => (img.src = url),
      () => (drawings.delete(key), img.remove()),
    );
  }
}

// Light Markdown with headings, lists, tables and code. The text is escaped before anything is added.
function paper(text) {
  const out = [],
    rows = text.split(/\r?\n/),
    cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => styled(c.trim()));
  let list = "";
  const close = () => {
    if (list) out.push(`</${list}>`);
    list = "";
  };
  for (let i = 0; i < rows.length; i++) {
    const row = rows[i],
      head = row.match(/^(#{1,4}) +(.+)/),
      item = row.match(/^\s*([-*]|\d+[.)]) +(.*)/);
    if (/^\s*```/.test(row)) {
      const code = [];
      while (++i < rows.length && !/^\s*```/.test(rows[i])) code.push(rows[i]);
      close();
      out.push(`<pre>${esc(code.join("\n"))}</pre>`);
    } else if (/^\s*\|/.test(row) && /^\s*\|[\s:|-]+$/.test(rows[i + 1] || "")) {
      const body = [];
      const top = cells(row);
      for (i += 2; i < rows.length && /^\s*\|/.test(rows[i]); i++) body.push(cells(rows[i]));
      i--;
      close();
      out.push(sheet([top, ...body]));
    } else if (head) {
      close();
      out.push(`<h${head[1].length + 1}>${styled(head[2])}</h${head[1].length + 1}>`);
    } else if (item) {
      const kind = /\d/.test(item[1]) ? "ol" : "ul";
      if (kind !== list) {
        close();
        out.push(kind === "ol" ? `<ol start="${parseInt(item[1])}">` : "<ul>");
        list = kind;
      }
      out.push(`<li>${styled(item[2])}</li>`);
    } else if (/^\s*([-*_])\1{2,}\s*$/.test(row)) {
      close();
      out.push("<hr>");
    } else if (row.trim()) {
      close();
      const lines = [row];
      while (i + 1 < rows.length && rows[i + 1].trim() && !/^(\s*([-*]|\d+[.)]) |#{1,4} |\s*\||\s*```)/.test(rows[i + 1])) lines.push(rows[++i]);
      out.push(`<p>${styled(lines.join("\n"))}</p>`);
    }
  }
  close();
  return out.join("");
}
// The first row is the head. Cells are HTML already.
const sheet = ([top = [], ...rest]) =>
  `<div class="sheet" tabindex="0" role="region" aria-label="Table"><table><thead><tr>${top.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rest.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const SHEET_ROWS = 1000;
function csvRows(text, comma) {
  const rows = [[]];
  let cell = "",
    quoted = false;
  for (let i = 0; i < text.length && rows.length <= SHEET_ROWS + 1; i++) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') cell += text[++i];
      else quoted = false;
    } else if (c === '"' && !cell) quoted = true;
    else if (c === comma || c === "\n") {
      rows.at(-1).push(cell.replace(/\r$/, ""));
      cell = "";
      if (c === "\n") rows.push([]);
    } else cell += c;
  }
  if (cell || rows.at(-1).length) rows.at(-1).push(cell);
  return rows.filter((r) => r.some((c) => c.trim()));
}
function docBody(d) {
  const end = docEnding(d.name);
  if (d.text !== undefined) {
    const cut = d.cut ? "<p>This is the start. Download it for the rest.</p>" : "";
    if (end === "svg") return `<img alt="${esc(d.name)}" src="${svgUrl(d.text)}">`;
    if (end === "md") return paper(d.text) + cut;
    if (end === "csv" || end === "tsv") {
      const rows = csvRows(d.text, end === "tsv" ? "\t" : d.text.split("\n")[0].split(";").length > d.text.split("\n")[0].split(",").length ? ";" : ",");
      return sheet(rows.slice(0, SHEET_ROWS).map((r) => r.map(esc))) + (rows.length > SHEET_ROWS || d.cut ? `<p>These are the first ${SHEET_ROWS} rows. Download it for the rest.</p>` : "");
    }
    // Nothing in the page may run, and it can neither load nor open anything.
    if (end === "html") return `<iframe sandbox title="${esc(d.name)}" srcdoc="${esc(d.text)}"></iframe>${cut}`;
    return `<pre>${esc(d.text)}</pre>${cut}`;
  }
  if (!d.parts) return "<p>There is no preview of this one. Download it to open it.</p>";
  const pages = +(d.parts[0]?.text?.match(/^PDF: (\d+) pages/)?.[1] || 0);
  return (pages > 12 ? `<p>These are the first 12 of ${pages} pages. Download it for the rest.</p>` : "") + d.parts.filter((p, i) => i || !pages).map((p) => (p.type === "text" ? (/^Page \d+ preview$/.test(p.text) || (pages && pages <= 12) ? "" : pages ? `<pre>${esc(p.text)}</pre>` : paper(p.text)) : `<img alt="" src="${esc(p.image_url.url)}">`)).join("");
}
const docBlob = async (slot, id) => {
  const d = await api(slot + "/documents", { command: "get", id });
  return { name: d.name, blob: new Blob([Uint8Array.from(atob(d.data), (c) => c.charCodeAt(0))]) };
};
// On a wide screen a document opens beside the chat, so both can be read. On a small one it covers the page.
const docPane = document.querySelector("#doc-pane");
let paneAsk = 0;
function closePane() {
  paneAsk++;
  if (docPane.hidden) return;
  docPane.hidden = true;
  docPane.replaceChildren();
  docPane.dispatchEvent(new Event("close"));
  document.body.classList.remove("reading");
  showSide();
}
async function openDocument(slot, id, from = "") {
  const list = [...state.messages || [], ...older.rows].flatMap((m) => m.documents || []),
    name = (docList.slot === slot && docList.rows.find((r) => r.id === id)?.name) || list.find((d) => d.id === id)?.name || "";
  const mine = ++paneAsk;
  const play = /^(mp4|m4v|webm|mov|mp3|wav|ogg|m4a|flac)$/.test(docEnding(name)) && (await docBlob(slot, id));
  const d = play ? { name: play.name } : await api(slot + "/documents", { command: "view", id });
  if (mine !== paneAsk) return; // another one was opened meanwhile
  const beside = sideRoom.matches && !modal.open,
    place = beside ? docPane : modal;
  if (beside) docPane.dispatchEvent(new Event("close"));
  place.innerHTML = `<div class="reader"><div class="row between"><h2>${esc(d.name)}</h2><div class="row"><button type="button" data-doc-save="${slot}/${id}">Download</button>${from === "list" ? `<button type="button" class="plain danger" data-doc-delete="${slot}/${id}">Delete document</button>` : ""}<button type="button" class="plain" data-doc-close>Close</button></div></div><div class="paper">${play ? "" : docBody(d)}</div></div>`;
  if (play) {
    const player = document.createElement(docKind(name) === "Sound" ? "audio" : "video"),
      url = URL.createObjectURL(play.blob);
    player.controls = true;
    player.src = url;
    place.querySelector(".paper").append(player);
    place.addEventListener("close", () => (player.pause(), URL.revokeObjectURL(url)), { once: true });
  }
  if (!beside) return modal.showModal();
  docPane.hidden = false;
  docPane.scrollTop = 0;
  document.body.classList.add("reading");
  showSide();
  docPane.focus({ preventScroll: true });
}
docPane.addEventListener("keydown", (e) => e.key === "Escape" && closePane());

// Memory: every document, with a search.
let docList = { slot: null, query: "", rows: [], more: false };
async function loadDocuments(slot, query = "", before) {
  const found = await api(slot + "/documents", { command: "list", query, before });
  if (current !== slot || tab !== "Memory") return;
  docList = { ...found, slot, query, rows: before ? [...docList.rows, ...found.rows] : found.rows };
  const node = $("#documents"),
    g = docList;
  if (!node) return;
  node.hidden = !g.count;
  if (!g.count) return;
  if (!node.firstChild)
    node.innerHTML = `<div class="row between head"><h2>Documents</h2><small data-used></small></div><p>What the agent wrote or sent you, and files you gave it.</p><form id="doc-search" class="row" role="search"><input name="q" type="search" maxlength="200" aria-label="Search documents" placeholder="What is it about?"><button>Search</button></form><div class="docs"></div><div class="row"><button type="button" data-doc-more>Show older</button></div>`;
  node.querySelector("[data-used]").textContent = `${g.count} ${g.count === 1 ? "document" : "documents"}, ${Math.max(0.1, g.used / 1e6).toFixed(1)} MB of ${Math.round(g.room / 1e6)} MB`;
  node.querySelector(".docs").innerHTML = g.rows.map((r) => docCard(slot, r)).join("") || "<p>No document matches. Try other words.</p>";
  node.querySelector("[data-doc-more]").hidden = !g.more;
  showDrawings(node);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest?.("[data-doc],[data-doc-save],[data-doc-delete],[data-doc-more],[data-doc-close]");
  if (!b) return;
  if ("docClose" in b.dataset) return docPane.contains(b) ? closePane() : modal.close();
  try {
    const [slot, id] = (b.dataset.doc || b.dataset.docSave || b.dataset.docDelete || "").split("/");
    if (b.dataset.doc) return await openDocument(slot, +id, b.closest("#documents") ? "list" : "");
    if (b.dataset.docSave) {
      const { name, blob } = await docBlob(slot, +id),
        a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      a.click();
      return setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }
    if (b.dataset.docDelete) {
      if (!confirm("Delete this document? It also leaves the chat.")) return;
      await api(slot + "/documents", { command: "delete", id: +id });
      modal.close();
      closePane();
      return await loadDocuments(slot, docList.query);
    }
    await loadDocuments(docList.slot, "", docList.rows.at(-1).id);
  } catch (err) {
    notice(err.message);
  }
});
document.addEventListener("submit", (e) => {
  if (e.target.id !== "doc-search") return;
  e.preventDefault();
  loadDocuments(current, e.target.elements.q.value.trim()).catch((err) => notice(err.message));
});
