// Archived pictures. Pages name them, and each is fetched once when it comes into view.
const pictureData = new Map(), // "slot/id" to its picture, newest use last
  pictureWaiting = new Map();
let gallery = { slot: null, query: "", rows: [], more: false };

async function pictureUrl(slot, id) {
  const key = slot + "/" + id;
  let url = pictureData.get(key);
  if (!url) {
    if (!pictureWaiting.has(key))
      pictureWaiting.set(key, api(slot + "/pictures", { command: "get", id }).finally(() => pictureWaiting.delete(key)));
    url = (await pictureWaiting.get(key)).url;
  }
  pictureData.delete(key);
  pictureData.set(key, url);
  if (pictureData.size > 80) pictureData.delete(pictureData.keys().next().value);
  return url;
}
// The space is held from the start, so the page does not jump when it arrives.
const pictureTag = (slot, p, tall, label) =>
  `<button type="button" class="shot" data-shot="${slot}/${p.id}" aria-label="Open ${esc(label || "picture")}" style="aspect-ratio:${p.width}/${p.height};width:min(100%,${Math.round(Math.min(p.width, (tall * p.width) / p.height))}px)"><img alt="" ${pictureData.has(slot + "/" + p.id) ? `src="${pictureData.get(slot + "/" + p.id)}"` : ""}></button>`;
const pictureRow = (slot, list) => (list?.length ? `<div class="shots">${list.map((p) => pictureTag(slot, p, list.length > 1 ? 120 : 300)).join("")}</div>` : "");
const pictureSeen = new IntersectionObserver(
  (entries) => {
    for (const { isIntersecting, target } of entries) {
      if (!isIntersecting) continue;
      pictureSeen.unobserve(target);
      const [slot, id] = target.dataset.shot.split("/");
      pictureUrl(slot, +id).then(
        (url) => (target.firstElementChild.src = url),
        () => target.classList.add("gone"),
      );
    }
  },
  { rootMargin: "300px" },
);
function showPictures(root) {
  for (const b of root.querySelectorAll(".shot")) if (!b.firstElementChild.getAttribute("src")) pictureSeen.observe(b);
}
async function openPicture(slot, id) {
  const url = await pictureUrl(slot, id),
    row = gallery.slot === slot && gallery.rows.find((r) => r.id === id);
  modal.innerHTML = `<div class="viewer"><img alt="${esc(row?.about || "Picture " + id)}" src="${url}">${row ? `<p>${esc(row.about || "Not described yet.")}</p><small>${esc([row.name, row.place, date(row.t)].filter(Boolean).join(", "))}</small>` : ""}<div class="row">${btn("close", "Close")}${row ? `<button type="button" class="plain danger" data-shot-delete="${slot}/${id}">Delete picture</button>` : ""}</div></div>`;
  modal.showModal();
}

// Memory: everything in the archive, with a search.
async function loadGallery(slot, query = "", before) {
  const found = await api(slot + "/pictures", { command: "list", query, before });
  if (current !== slot || tab !== "Memory") return;
  gallery = { ...found, slot, query, rows: before ? [...gallery.rows, ...found.rows] : found.rows };
  drawGallery();
}
function drawGallery() {
  const node = $("#gallery"),
    g = gallery;
  if (!node) return;
  node.hidden = !g.count;
  if (!g.count) return;
  if (!node.firstChild)
    node.innerHTML = `<div class="row between head"><h2>Pictures</h2><small data-used></small></div><p>Every picture you sent or the agent was given, kept small. The agent can search them and look again.</p><form id="gallery-search" class="row" role="search"><input name="q" type="search" maxlength="200" aria-label="Search pictures" placeholder="What does it show?"><button>Search</button></form><div class="gallery"></div><div class="row"><button type="button" data-shot-more>Show older</button></div>`;
  node.querySelector("[data-used]").textContent = `${g.count} ${g.count === 1 ? "picture" : "pictures"}, ${Math.max(0.1, g.used / 1e6).toFixed(1)} MB of ${Math.round(g.room / 1e6)} MB`;
  node.querySelector(".gallery").innerHTML = g.rows.map((r) => pictureTag(g.slot, r, 130, (r.about || r.name || "picture").slice(0, 120))).join("") || "<p>No picture matches. Try other words.</p>";
  node.querySelector("[data-shot-more]").hidden = !g.more;
  showPictures(node);
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest?.("[data-shot],[data-shot-more],[data-shot-delete]");
  if (!b) return;
  try {
    if (b.dataset.shot) {
      const [slot, id] = b.dataset.shot.split("/");
      return await openPicture(slot, +id);
    }
    if (b.dataset.shotDelete) {
      if (!confirm("Delete this picture? The agent can no longer look at it.")) return;
      const [slot, id] = b.dataset.shotDelete.split("/");
      await api(slot + "/pictures", { command: "delete", id: +id });
      pictureData.delete(slot + "/" + id);
      modal.close();
      return await loadGallery(slot, gallery.query);
    }
    await loadGallery(gallery.slot, "", gallery.rows.at(-1).id);
  } catch (err) {
    notice(err.message);
  }
});
document.addEventListener("submit", (e) => {
  if (e.target.id !== "gallery-search") return;
  e.preventDefault();
  loadGallery(current, e.target.elements.q.value.trim()).catch((err) => notice(err.message));
});
