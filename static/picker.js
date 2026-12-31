// Choosing devices or tools, one group at a time. The everyday ones come first
// and technical ones are folded away. Used for a connection and for an agent.
function picker(node, { chosen, empty = "", changed = () => {} }) {
  let list = [],
    group = "",
    word = "";
  const groups = () => [...new Set(list.map((o) => o.group || ""))];
  const inGroup = (g) => list.filter((o) => (o.group || "") === g);
  const count = (items) => items.filter((o) => chosen.has(o.id)).length;
  const reading = (now) =>
    /^\d{4}-\d\d-\d\dT/.test(now) ? new Date(now).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : now;
  const row = (o) =>
    `<label class="check" title="${esc(o.id)}"><input type="checkbox" value="${esc(o.id)}" ${chosen.has(o.id) ? "checked" : ""}><span>${esc(word ? o.name || o.id : o.short || o.name)}${(word && o.group ? o.group : o.now) ? `<small>${esc(word && o.group ? o.group : reading(o.now))}</small>` : ""}</span></label>`;
  const grid = (items) => `<div class="picks">${items.slice(0, 300).map(row).join("")}</div>${items.length > 300 ? `<p>Showing the first 300 of ${items.length}. Search to find the rest.</p>` : ""}`;
  function shown() {
    if (word) return list.filter((o) => [o.id, o.name, o.short, o.group].join(" ").toLowerCase().includes(word));
    return inGroup(group);
  }
  function counts() {
    node.querySelector("[data-picked]").textContent = `${chosen.size} chosen`;
    // A dash while only some are chosen. The next press then selects the rest.
    const every = node.querySelector("[data-pick-every]"),
      total = count(list);
    every.checked = list.length > 0 && total === list.length;
    every.indeterminate = total > 0 && total < list.length;
    for (const b of node.querySelectorAll("[data-pick-group]")) {
      const items = inGroup(b.dataset.pickGroup),
        n = count(items);
      b.querySelector("small").textContent = n ? `${n} of ${items.length}` : items.length;
      b.classList.toggle("some", !!n);
    }
    const fold = node.querySelector(".fold summary");
    if (fold) {
      const items = shown().filter((o) => o.detail),
        n = count(items);
      fold.textContent = `${items.length} technical ${items.length === 1 ? "detail" : "details"}${n ? `, ${n} chosen` : ""}`;
    }
    changed();
  }
  function body() {
    const items = shown(),
      main = word ? items : items.filter((o) => !o.detail),
      rest = word ? [] : items.filter((o) => o.detail),
      all = main.length > 0 && main.every((o) => chosen.has(o.id));
    for (const b of node.querySelectorAll("[data-pick-group]"))
      b.dataset.pickGroup === group && !word ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current");
    node.querySelector(".group-items").innerHTML = items.length
      ? `<div class="row between" ${!word && !group && groups().length < 2 ? "hidden" : ""}><h4>${esc(word ? "Search results" : group || "Everything")}</h4>${main.length > 1 ? `<button type="button" class="plain" data-pick-all="${all ? "" : 1}">${all ? "Clear these" : `Select these ${main.length}`}</button>` : ""}</div>${main.length ? grid(main) : "<p>Only technical details here.</p>"}${rest.length ? `<details class="fold" ${main.length ? "" : "open"}><summary></summary>${grid(rest)}</details>` : ""}`
      : `<p>${list.length ? "Nothing matches." : empty}</p>`;
    counts();
  }
  function draw() {
    const names = groups(),
      ideas = list.filter((o) => o.suggest);
    if (!names.includes(group)) group = names.find((g) => count(inGroup(g))) ?? names[0] ?? "";
    node.innerHTML = `<div class="picker-top" ${list.length ? "" : "hidden"}><label class="check"><input type="checkbox" data-pick-every><span>Select all ${list.length}</span></label><small data-picked role="status"></small>${ideas.length && list.length > 8 ? `<button type="button" data-pick-ideas>Choose the ${ideas.length} most useful</button>` : ""}<input type="search" aria-label="Search everything" placeholder="Search" value="${esc(word)}" ${list.length < 9 ? "hidden" : ""}></div>
 <div class="picker-main ${names.length > 1 ? "" : "single"}">${names.length > 1 ? `<nav aria-label="Groups">${names.map((g) => `<button type="button" data-pick-group="${esc(g)}"><span>${esc(g)}</span><small></small></button>`).join("")}</nav>` : ""}<div class="group-items"></div></div>`;
    node.querySelector("input[type=search]").oninput = (e) => {
      word = e.target.value.trim().toLowerCase();
      body();
    };
    if (names.length > 1) node.closest("dialog")?.classList.add("wide"); // room for both columns
    body();
  }
  node.onchange = (e) => {
    if (e.target.type !== "checkbox") return;
    if ("pickEvery" in e.target.dataset) {
      for (const o of list) chosen[e.target.checked ? "add" : "delete"](o.id);
      return body();
    }
    chosen[e.target.checked ? "add" : "delete"](e.target.value);
    counts();
    const main = shown().filter((o) => word || !o.detail),
      all = node.querySelector("[data-pick-all]");
    if (all) {
      const full = main.every((o) => chosen.has(o.id));
      all.dataset.pickAll = full ? "" : 1;
      all.textContent = full ? "Clear these" : `Select these ${main.length}`;
    }
  };
  node.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if ("pickGroup" in b.dataset) {
      group = b.dataset.pickGroup;
      word = node.querySelector("input[type=search]").value = "";
    } else if ("pickAll" in b.dataset) {
      for (const o of shown()) if (word || !o.detail) chosen[b.dataset.pickAll ? "add" : "delete"](o.id);
    } else if ("pickIdeas" in b.dataset) for (const o of list) o.suggest && chosen.add(o.id);
    body();
    if ("pickAll" in b.dataset) node.querySelector("[data-pick-all]")?.focus();
  };
  return {
    show(items) {
      list = items;
      draw();
    },
  };
}
