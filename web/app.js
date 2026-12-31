const el = (id) => document.getElementById(id);
const put = (id, value) => (el(id).textContent = value);
const millis = (n) =>
  n == null
    ? "—"
    : n < 1000
      ? Math.round(n) + " ms"
      : (n / 1000).toFixed(1) + " s";
const time = (ts) =>
  new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
let key = "",
  pendingRun = false,
  selected = null,
  series = [],
  requestKey = null,
  generation = 0;

async function request(path, init = {}, secret = key) {
  const headers = new Headers(init.headers);
  if (secret) headers.set("X-API-Key", secret);
  const response = await fetch(path, {
    ...init,
    headers,
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Request failed (" + response.status + ")",
    );
  }
  return response.json();
}

function draw() {
  const svg = el("chart"),
    w = svg.clientWidth,
    h = svg.clientHeight - 28;
  svg.replaceChildren();
  if (!series.length) return;
  const peak = Math.max(4, ...series.map((b) => b.submitted));
  const max = Math.ceil(peak / 4) * 4;
  const step = (w - 46) / series.length;
  function add(tag, attrs, label) {
    const node = document.createElementNS(svg.namespaceURI, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (label != null) node.textContent = label;
    svg.append(node);
    return node;
  }
  for (let i = 0; i <= 4; i++) {
    const y = 10 + ((h - 10) * i) / 4;
    add("line", { x1: 34, x2: w, y1: y, y2: y });
    add("text", { x: 28, y: y + 4, "text-anchor": "end" }, (max * (4 - i)) / 4);
  }
  series.forEach((b, i) => {
    const x = 38 + i * step;
    for (const field of ["submitted", "failed"]) {
      const height = ((h - 10) * b[field]) / max;
      const bar = add("rect", {
        class: field,
        x,
        y: h - height,
        width: step * 0.72,
        height,
        rx: 2,
      });
      const title = document.createElementNS(svg.namespaceURI, "title");
      title.textContent =
        new Date(b.ts).toLocaleString() + " · " + b[field] + " " + field;
      bar.append(title);
    }
    if (i % (w < 600 ? 6 : 3) === 0)
      add(
        "text",
        { x, y: h + 21 },
        el("hours").value === "168"
          ? new Date(b.ts).toLocaleDateString([], {
              month: "short",
              day: "numeric",
            })
          : time(b.ts),
      );
  });
  if (!series.some((b) => b.submitted))
    add(
      "text",
      { x: w / 2, y: h / 2 - 10, "text-anchor": "middle" },
      "No submissions in this window",
    );
}
new ResizeObserver(draw).observe(el("chart"));

function showStats({ stats: s, buckets, mode }) {
  put("total", s.total.toLocaleString());
  put("cache", s.cached + " cache hits");
  const done = s.succeeded + s.failed;
  put("rate", done ? ((s.succeeded * 100) / done).toFixed(1) + "%" : "—");
  put("completed", s.succeeded + " succeeded · " + s.failed + " failed");
  put("workers", s.workers);
  put("queue", s.outstanding + " outstanding");
  put("latency", millis(s.p95));
  put("updated", "Updated " + time(s.observed));
  put("mode", mode === "demo" ? "Demo · rules" : "Model mode");
  put(
    "engine",
    mode === "demo"
      ? "Demo mode uses a fixed playbook."
      : "This incident will be sent to the configured model.",
  );
  series = buckets;
  draw();
}

function display(runs) {
  el("rows").replaceChildren();
  for (const r of runs) {
    const row = el("rows").insertRow();
    const button = document.createElement("button");
    button.textContent = r.prompt;
    button.onclick = () => inspect(r.id);
    row.insertCell().append(button);
    const status = row.insertCell();
    status.className = r.status;
    status.textContent = r.cached ? "cached" : r.status;
    for (const value of [
      r.attempts,
      millis(r.duration),
      new Date(r.created).toLocaleString(),
    ])
      row.insertCell().textContent = value;
  }
  el("history").hidden = !key || !runs.length;
  el("locked").hidden = !!key;
  if (key && !runs.length)
    put("notice", "No runs yet. Submit an incident to get started.");
}

async function refresh() {
  const current = ++generation;
  try {
    const [stats, runs] = await Promise.all([
      request("/summary?hours=" + el("hours").value),
      key ? request("/runs") : [],
    ]);
    if (current !== generation) return;
    put("notice", "");
    put("live", "Live");
    el("live").className = "";
    showStats(stats);
    display(runs);
  } catch (err) {
    if (current !== generation) return;
    put("live", "Disconnected");
    el("live").className = "offline";
    put("notice", err.message + ". Data may be stale. Retrying automatically.");
  }
}

function openPanel(id, title) {
  for (const name of ["login", "create", "detail"])
    el(name).hidden = name !== id;
  put("title", title);
  put("error", "");
  if (!el("modal").open) el("modal").showModal();
  if (id !== "detail") el(id).querySelector("input,textarea").focus();
}

async function inspect(id) {
  selected = id;
  openPanel("detail", "Run details");
  put("detail", "Loading…");
  while (selected === id) {
    try {
      const r = await request("/runs/" + id);
      if (selected !== id) return;
      const details = el("detail");
      details.replaceChildren();
      for (const [label, value] of [
        ["Incident", r.prompt],
        [
          "Status",
          r.status +
            (r.cached ? " · cached" : "") +
            " · " +
            r.attempts +
            (r.attempts === 1 ? " attempt" : " attempts"),
        ],
        [
          "Engine",
          r.state.engine === "rules" ? "Demo playbook" : r.state.engine,
        ],
        ["Category", r.state.category],
        ["Advice", r.state.advice],
        ["Error", r.error],
        ["Worker", r.owner],
        ["Run ID", r.id],
      ]) {
        if (!value) continue;
        const caption = document.createElement("small"),
          p = document.createElement("p");
        caption.textContent = label;
        p.textContent = value;
        details.append(caption, p);
      }
      if (["succeeded", "failed"].includes(r.status)) {
        refresh();
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 1200));
    } catch (err) {
      if (selected === id) put("error", err.message);
      return;
    }
  }
}

el("modal").onclose = () => {
  selected = null;
  el("key").value = "";
  put("detail", "");
};
el("close").onclick = () => el("modal").close();
el("new").onclick = () => {
  pendingRun = true;
  key
    ? openPanel("create", "New run")
    : openPanel("login", "Connect to submit a run");
};
el("access").onclick = el("unlock").onclick = () => {
  pendingRun = false;
  if (!key) return openPanel("login", "Connect to AgentOps");
  key = "";
  generation++;
  display([]);
  put("access", "Connect");
  el("create").reset();
  requestKey = null;
  refresh();
};
function submitForm(name, action) {
  el(name).onsubmit = async (event) => {
    event.preventDefault();
    const button = el(name).querySelector("button");
    button.disabled = true;
    put("error", "");
    try {
      await action();
    } catch (err) {
      put("error", err.message);
    } finally {
      button.disabled = false;
    }
  };
}
submitForm("login", async () => {
  const candidate = el("key").value.trim();
  await request("/runs?limit=1", {}, candidate);
  if (!el("modal").open || el("login").hidden) return;
  key = candidate;
  el("key").value = "";
  put("access", "Disconnect");
  refresh();
  if (pendingRun) openPanel("create", "New run");
  else el("modal").close();
});
el("prompt").oninput = () => (requestKey = null);
submitForm("create", async () => {
  const prompt = el("prompt").value.trim();
  if (!prompt) throw new Error("Enter an incident description.");
  requestKey ??= crypto.randomUUID();
  const result = await request("/runs", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": requestKey,
    },
    body: JSON.stringify({ prompt }),
  });
  requestKey = null;
  el("create").reset();
  refresh();
  if (el("modal").open && !el("create").hidden) inspect(result.id);
});
el("hours").onchange = el("refresh").onclick = refresh;
refresh();
setInterval(() => {
  if (!document.hidden) refresh();
}, 10000);
