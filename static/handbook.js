// The handbook. Agents look things up in the same text with their handbook tool.
let handbook = null,
  bookPage = ""; // the page that is open
async function renderHandbook(page = bookPage) {
  handbook ||= await api("handbook");
  if (current !== "handbook") return;
  $("section").innerHTML = `<h1>Handbook</h1><p>How to set up and run your agents. They can look things up here too, so you can also just ask one.</p>
 <input type="search" data-book-search aria-label="Search the handbook" placeholder="Search the handbook" autocomplete="off">
 <div class="book"><nav aria-label="Handbook pages">${handbook.map((p, i) => `<button type="button" data-book="${i}">${esc(p.title)}</button>`).join("")}</nav><article class="box"></article></div>`;
  openPage(Math.max(0, handbook.findIndex((p) => p.title === page)));
}
function openPage(i) {
  const p = handbook[i];
  bookPage = p.title;
  mark();
  document.querySelectorAll("[data-book]").forEach((b) => (Number(b.dataset.book) === i ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  $(".book article").innerHTML =
    `<h2 tabindex="-1">${esc(p.title)}</h2><p>${esc(p.summary)}</p>` +
    p.sections.map((s) => (s.title ? `<h3>${esc(s.title)}</h3>` : "") + bookText(s.text)).join("");
}
// Paragraphs, lists and bold are all the handbook uses.
function bookText(text) {
  const line = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  let out = "", list = "";
  for (const row of text.split("\n")) {
    const item = row.match(/^(-|\d+\.) (.*)/),
      kind = item ? (item[1] === "-" ? "ul" : "ol") : "";
    if (kind !== list) out += (list ? `</${list}>` : "") + (kind ? `<${kind}>` : "");
    list = kind;
    out += item ? `<li>${line(item[2])}</li>` : row.trim() ? `<p>${line(row)}</p>` : "";
  }
  return out + (list ? `</${list}>` : "");
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-book]");
  if (!b) return;
  openPage(Number(b.dataset.book));
  const head = $(".book h2");
  head.focus({ preventScroll: true });
  if (head.getBoundingClientRect().top < 0 || head.getBoundingClientRect().top > innerHeight - 80) head.scrollIntoView();
});
document.addEventListener("input", (e) => {
  if (!("bookSearch" in e.target.dataset)) return;
  const words = e.target.value.toLowerCase().split(/\s+/).filter(Boolean);
  let first = -1;
  document.querySelectorAll("[data-book]").forEach((b, i) => {
    const text = JSON.stringify(handbook[i]).toLowerCase();
    b.hidden = !words.every((w) => text.includes(w));
    // A title that matches is a better place to start than a mention.
    if (!b.hidden && (first < 0 || (words.some((w) => handbook[i].title.toLowerCase().includes(w)) && !words.some((w) => handbook[first].title.toLowerCase().includes(w))))) first = i;
  });
  if (first >= 0) openPage(first);
  else $(".book article").innerHTML = "<p>Nothing matches. Try another word, or ask an agent.</p>";
});
