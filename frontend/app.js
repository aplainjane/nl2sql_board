// @ts-check
// NL2SQL 过程展示 · 前端。只消费 contract/nl2sql.schema.json 定义的数据（类型见 contract/types.d.ts）。
// 真跑和看示例走同一个入口 handle(event)：真跑读 /api/run 的 SSE，示例读 /fixtures/demo_run.jsonl。

/** @typedef {import('../contract/types').RunEvent} RunEvent */
/** @typedef {import('../contract/types').StageId} StageId */
/** @typedef {import('../contract/types').Task} Task */
/** @typedef {import('../contract/types').Mention} Mention */
/** @typedef {import('../contract/types').ParsePayload} ParsePayload */
/** @typedef {import('../contract/types').LinkPayload} LinkPayload */
/** @typedef {import('../contract/types').PlanPayload} PlanPayload */
/** @typedef {import('../contract/types').SqlPayload} SqlPayload */
/** @typedef {import('../contract/types').TraceStep} TraceStep */
/** @typedef {import('../contract/types').Clause} Clause */
/** @typedef {import('../contract/types').ExecResult} ExecResult */
/** @typedef {import('../contract/types').Meta} Meta */
/** @typedef {import('../contract/types').QuestionList} QuestionList */

/** @type {{id: StageId, num: string, code: string, title: string, ask: string}[]} */
const STAGES = [
  { id: "parse", num: "01", code: "PARSE · 目标锁定", title: "读懂问题", ask: "题目到底要什么？" },
  { id: "link", num: "02", code: "LINK · 结构扫描", title: "对上数据库", ask: "每个词落在库里的哪张表、哪一列？" },
  { id: "plan", num: "03", code: "PLAN · 武装组装", title: "拼出条件", ask: "怎么连表、怎么筛、怎么算？" },
  { id: "sql", num: "04", code: "EXECUTE · 发射验证", title: "写出并验证 SQL", ask: "SQL 能跑吗？结果对吗？" },
];
const KIND_CODE = {
  entity: "ENTITY", attribute: "ATTR", value: "VALUE", time: "TIME",
  condition: "COND", aggregate: "AGG", order: "ORDER", limit: "LIMIT",
};
const CLAUSE_CODE = {
  from: "SRC", join: "JNT", filter: "FLT", group: "GRP", aggregate: "AGG",
  having: "HAV", select: "SEL", distinct: "DST", order: "ORD", limit: "LIM",
};

const KIND_LABEL = {
  entity: "实体", attribute: "属性", value: "取值", time: "时间",
  condition: "条件", aggregate: "统计", order: "排序", limit: "数量",
};
const CLAUSE_LABEL = {
  from: "出发表", join: "连接", filter: "过滤", group: "分组", aggregate: "统计",
  having: "分组后过滤", select: "输出列", distinct: "去重", order: "排序", limit: "取前几条",
};
const PHASES = [
  { title: "筛选", kinds: ["filter", "having"] },
  { title: "计算", kinds: ["group", "aggregate"] },
  { title: "输出", kinds: ["select", "distinct", "order", "limit"] },
];
const ROWS_LABEL = { one: "一行", few: "几行", many: "多行", unknown: "不确定" };
// 每个条件一个颜色，第 3 步的卡片和第 4 步的 SQL 片段用同一个颜色
const CLAUSE_COLORS = [
  ["#6a96ff", "rgba(106,150,255,.16)"], ["#ffb020", "rgba(255,176,32,.16)"], ["#b48cff", "rgba(180,140,255,.16)"],
  ["#3fd5ff", "rgba(63,213,255,.14)"], ["#ff6257", "rgba(255,98,87,.16)"], ["#3ee08f", "rgba(62,224,143,.15)"],
  ["#e0c27a", "rgba(224,194,122,.16)"], ["#ff6fb5", "rgba(255,111,181,.16)"], ["#a3afbf", "rgba(163,175,191,.15)"],
  ["#5fe0d0", "rgba(95,224,208,.15)"],
];

const $ = (/** @type {string} */ s, /** @type {ParentNode} */ root = document) => /** @type {HTMLElement} */ (root.querySelector(s));
const esc = (/** @type {any} */ v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] || c));
const fmtMs = (/** @type {number} */ ms) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} 秒`);
const fmtVal = (/** @type {any} */ v) => (v === null || v === undefined ? "NULL" : typeof v === "string" ? `'${v}'` : String(v));

// ---------------------------------------------------------------- state

/**
 * @typedef {{status: "waiting"|"running"|"done"|"failed", trace: TraceStep[], data: any, error: string|null, elapsed: number|null}} StageState
 */
const state = {
  /** @type {Task|null} */ task: null,
  /** @type {"live"|"fixture"|null} */ mode: null,
  /** @type {string|null} */ model: null,
  /** @type {Record<string, StageState>} */ stages: {},
  /** @type {Record<string, Mention>} */ mentions: {},
  /** @type {Record<string, {clause: Clause, color: string[]}>} */ clauses: {},
  running: false,
  /** @type {AbortController|null} */ abort: null,
  /** @type {(() => void)|null} */ waitNext: null,
  /** @type {Meta|null} */ meta: null,
};

function reset() {
  state.task = null; state.mode = null; state.model = null; state.mentions = {}; state.clauses = {};
  for (const s of STAGES) state.stages[s.id] = { status: "waiting", trace: [], data: null, error: null, elapsed: null };
  $("#main").hidden = false;
  $("#empty").hidden = true;
  $("#foot").textContent = "";
  renderStepper();
  $("#stages").innerHTML = STAGES.map((s) => `
    <section class="stage s-${s.id}" id="stage-${s.id}" hidden>
      <span class="rail"></span><span class="sweep"></span>
      <div class="stage-head"><span class="num">${s.num}</span><div class="ttl"><span class="code">PHASE ${s.num} · ${s.code}</span><h2>${s.title}</h2></div><span class="ask">${s.ask}</span><span class="time"></span></div>
      <div class="summary"></div>
      <div class="body"></div>
      <details class="trace"><summary>过程记录 · LOG（0 步）</summary><ol></ol></details>
    </section>`).join("");
}

// ---------------------------------------------------------------- events

/** @param {RunEvent} ev */
function handle(ev) {
  switch (ev.type) {
    case "run_started":
      reset();
      state.task = ev.task; state.mode = ev.mode; state.model = ev.model;
      renderQuestion();
      break;
    case "stage_started": {
      const st = state.stages[ev.stage];
      st.status = "running";
      const sec = $(`#stage-${ev.stage}`);
      sec.hidden = false;
      sec.classList.remove("deploy"); void sec.offsetWidth; sec.classList.add("deploy");
      $(".body", sec).innerHTML = `<div class="working"><div class="bar-scan"></div>SCANNING · 正在进行<span class="dots"></span><span class="last"></span></div>`;
      renderStepper();
      sec.scrollIntoView({ behavior: "smooth", block: "nearest" });
      break;
    }
    case "stage_trace": {
      const st = state.stages[ev.stage];
      st.trace.push(ev.step);
      appendTrace(ev.stage, ev.step, st.trace.length);
      const last = $(`#stage-${ev.stage} .working .last`);
      if (last) last.textContent = ev.step.summary;
      break;
    }
    case "stage_completed": {
      const st = state.stages[ev.stage];
      st.status = "done"; st.data = ev.data; st.elapsed = ev.elapsed_ms;
      const sec = $(`#stage-${ev.stage}`);
      $(".time", sec).textContent = `用时 ${fmtMs(ev.elapsed_ms)}`;
      $(".summary", sec).textContent = ev.data.summary || "";
      const body = $(".body", sec);
      body.classList.remove("reveal"); void body.offsetWidth; body.classList.add("reveal");
      if (ev.stage === "parse") renderParse(body, ev.data);
      else if (ev.stage === "link") renderLink(body, ev.data);
      else if (ev.stage === "plan") renderPlan(body, ev.data);
      else if (ev.stage === "sql") renderSql(body, ev.data);
      renderStepper();
      break;
    }
    case "stage_failed": {
      const st = state.stages[ev.stage];
      st.status = "failed"; st.error = ev.error;
      const sec = $(`#stage-${ev.stage}`);
      sec.hidden = false;
      $(".body", sec).innerHTML = `<p class="error">这一步没有完成：${esc(ev.error)}</p>`;
      renderStepper();
      break;
    }
    case "run_finished": {
      const parts = [];
      parts.push(ev.status === "completed" ? "四步全部完成" : ev.status === "cancelled" ? "已停止" : "中途失败");
      parts.push(`总用时 ${fmtMs(ev.elapsed_ms)}`);
      if (state.mode === "fixture") parts.push("这是示例数据（minidev-195，数据和结果取自真实数据库），没有调用模型");
      else if (state.model) parts.push(`模型 ${state.model}`);
      if (ev.usage && ev.usage.requests) parts.push(`模型请求 ${ev.usage.requests} 次，输入 ${ev.usage.input_tokens.toLocaleString()} / 输出 ${ev.usage.output_tokens.toLocaleString()} tokens`);
      $("#foot").textContent = parts.join(" · ");
      break;
    }
  }
}

// ---------------------------------------------------------------- question card & stepper

function renderQuestion() {
  const t = /** @type {Task} */ (state.task);
  const bits = [`TARGET · 数据库 <b>${esc(t.db_id)}</b>`];
  if (t.question_id) bits.push(esc(t.question_id));
  if (t.difficulty) bits.push(`难度 ${esc(t.difficulty)}`);
  if (state.mode === "fixture") bits.push(`<span class="tag">示例数据</span>`);
  $("#question .q-meta").innerHTML = bits.map((b) => `<span>${b}</span>`).join("");
  $("#question .q-text").innerHTML = highlight(t.question, []);
  $("#question .q-evidence").textContent = t.evidence ? `补充说明：${t.evidence}` : "";
}

/** Question text with the mentions marked. Positions are code points. @param {string} q @param {Mention[]} mentions */
function highlight(q, mentions) {
  const chars = Array.from(q);
  const spans = mentions.filter((m) => m.start !== null && m.end !== null).sort((a, b) => (a.start ?? 0) - (b.start ?? 0));
  let out = "", at = 0, i = 0;
  for (const m of spans) {
    const s = /** @type {number} */ (m.start), e = /** @type {number} */ (m.end);
    if (s < at) continue; // overlapping: keep the first
    out += esc(chars.slice(at, s).join(""));
    out += `<mark class="m k-${m.kind}" style="--i:${i++}" data-m="${esc(m.id)}" data-k="${KIND_CODE[m.kind] || ""}" title="${esc(KIND_LABEL[m.kind])}：${esc(m.label)}">${esc(chars.slice(s, e).join(""))}</mark>`;
    at = e;
  }
  return out + esc(chars.slice(at).join(""));
}

/** Flash phrases in the question card. @param {string[]} ids */
function flash(ids) {
  for (const id of ids) {
    document.querySelectorAll(`#question mark[data-m="${CSS.escape(id)}"]`).forEach((el) => {
      el.classList.remove("flash");
      void (/** @type {HTMLElement} */ (el)).offsetWidth;
      el.classList.add("flash");
    });
  }
}

/** @param {string[]} ids @param {boolean} on */
function focusMentions(ids, on) {
  for (const id of ids) {
    document.querySelectorAll(`#question mark[data-m="${CSS.escape(id)}"]`).forEach((el) => el.classList.toggle("focus", on));
  }
}

function renderStepper() {
  const label = { waiting: "等待", running: "进行中…", done: "完成", failed: "失败" };
  $("#stepper").innerHTML = STAGES.map((s) => {
    const st = state.stages[s.id];
    const extra = st.status === "done" && st.elapsed !== null ? ` · ${fmtMs(st.elapsed)}` : "";
    return `<li class="${st.status} s-${s.id}" data-s="${s.id}"><div class="n"><span class="c">${s.num}</span>${s.title}</div><div class="s">${label[st.status]}${extra}</div></li>`;
  }).join("");
  const busy = Object.values(state.stages).some((x) => x.status === "running");
  $("#light-run").className = `light ${busy ? "busy" : Object.values(state.stages).some((x) => x.status === "failed") ? "warn" : ""}`;
  document.querySelectorAll("#stepper li").forEach((li) => li.addEventListener("click", () => {
    const sec = $(`#stage-${/** @type {HTMLElement} */ (li).dataset.s}`);
    if (!sec.hidden) sec.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}

/** @param {StageId} stage @param {TraceStep} step @param {number} n */
function appendTrace(stage, step, n) {
  const sec = $(`#stage-${stage}`);
  $(".trace summary", sec).textContent = `过程记录 · LOG（${n} 步）`;
  const li = document.createElement("li");
  if (!step.ok) li.className = "bad";
  const tool = step.tool ? `<span class="tool">${esc(step.tool)}</span>` : step.kind === "thinking" ? `<span class="tool">思考</span>` : "";
  li.innerHTML = step.detail
    ? `<details><summary>${tool}${esc(step.summary)}</summary><pre>${esc(step.detail)}</pre></details>`
    : `${tool}${esc(step.summary)}`;
  $(".trace ol", sec).appendChild(li);
}

/** @param {Mention|undefined} m */
function chip(m, extra = "") {
  if (!m) return "";
  return `<span class="chip k-${m.kind}" data-m="${esc(m.id)}" ${extra}>${esc(m.text)}</span>`;
}

/** Hover/click on any [data-m] inside root points back into the question. @param {HTMLElement} root */
function wireMentions(root) {
  root.querySelectorAll("[data-m]").forEach((el) => {
    const ids = (/** @type {HTMLElement} */ (el).dataset.m || "").split(",").filter(Boolean);
    el.addEventListener("mouseenter", () => focusMentions(ids, true));
    el.addEventListener("mouseleave", () => focusMentions(ids, false));
    el.addEventListener("click", () => flash(ids));
  });
}

// ---------------------------------------------------------------- stage 1

/** @param {HTMLElement} body @param {ParsePayload} d */
function renderParse(body, d) {
  for (const m of d.mentions) state.mentions[m.id] = m;
  $("#question .q-text").innerHTML = highlight(/** @type {Task} */ (state.task).question, d.mentions);
  $("#question .q-text").classList.add("parsed");
  wireMentions($("#question"));

  const ordered = [...d.mentions].sort((a, b) => (a.start ?? 1e9) - (b.start ?? 1e9));
  const rows = ordered.map((m, i) => `
    <tr data-m="${esc(m.id)}" class="k-${m.kind}" style="--i:${i}">
      <td>${chip(m)}${m.start === null ? ' <span class="muted">（原句中没找到）</span>' : ""}</td>
      <td><span class="tag k-${m.kind}">${KIND_LABEL[m.kind]}</span></td>
      <td>${esc(m.label)}</td>
    </tr>`).join("");

  const shape = d.answer_shape;
  const cols = shape.columns.map((c) => `<span class="chip k-attribute" data-m="${esc(c.mention_ids.join(","))}">${esc(c.name)}</span>`).join("") || '<span class="muted">没有说明</span>';
  const ambs = d.ambiguities.length
    ? `<ol class="amb">${d.ambiguities.map((a) => `<li data-amb="${esc(a.id)}" data-m="${esc(a.mention_ids.join(","))}">${esc(a.question)}<span class="answer muted" hidden></span></li>`).join("")}</ol>`
    : '<p class="muted">没有需要确认的地方。</p>';

  body.innerHTML = `
    <h3>题目里起作用的片段</h3>
    <table class="grid readout"><thead><tr><th>片段</th><th>类型</th><th>含义</th></tr></thead><tbody>${rows}</tbody></table>
    <div class="two">
      <div class="box plate"><h3>答案应该长这样</h3>
        <dl><dt>输出</dt><dd>${cols}</dd><dt>行数</dt><dd>${ROWS_LABEL[shape.rows]}</dd>
        ${shape.order ? `<dt>排序</dt><dd>${esc(shape.order)}</dd>` : ""}</dl>
        ${shape.description ? `<p class="muted" style="margin:8px 0 0">${esc(shape.description)}</p>` : ""}
      </div>
      <div class="box ${d.ambiguities.length ? "caution" : ""}"><h3>${d.ambiguities.length ? "CAUTION · " : ""}要到库里确认的疑问</h3>${ambs}</div>
    </div>`;
  wireMentions(body);
}

// ---------------------------------------------------------------- stage 2

/** @param {HTMLElement} body @param {LinkPayload} d */
function renderLink(body, d) {
  // answer the questions left open in stage 1
  for (const r of d.resolutions) {
    const el = document.querySelector(`#stage-parse [data-amb="${CSS.escape(r.ambiguity_id)}"] .answer`);
    if (el) { el.textContent = `第 2 步的结论：${r.answer}`; /** @type {HTMLElement} */ (el).hidden = false; el.classList.remove("muted"); }
  }

  const tables = chainOrder(d);
  const valueOf = {};
  for (const l of d.links) if (l.column && l.stored_value !== null && l.stored_value !== undefined) valueOf[`${l.table}.${l.column}`] = l.stored_value;

  const linkedIds = d.links.map((l) => l.mention_id);
  const mentionList = Object.values(state.mentions).sort((a, b) => (a.start ?? 1e9) - (b.start ?? 1e9));
  const mentionsHtml = mentionList.map((m) => chip(m, linkedIds.includes(m.id) ? "" : 'style="opacity:.45" title="没有对应到库里"')).join("");

  const tablesHtml = tables.map((t) => `
    <div class="tbl">
      <div class="tbl-head" data-ref="${esc(t.name)}">${esc(t.name)}</div>
      ${t.columns.map((c) => `
        <div class="col ${c.used ? "" : "unused"}" data-ref="${esc(t.name)}.${esc(c.name)}" title="${esc(c.description || "")}">
          <span>${esc(c.name)}</span>${c.pk ? '<span class="pk">主键</span>' : ""}<span class="ty">${esc(c.type)}</span>
          ${valueOf[`${t.name}.${c.name}`] !== undefined ? `<span class="val">= ${esc(fmtVal(valueOf[`${t.name}.${c.name}`]))}</span>` : ""}
        </div>`).join("")}
    </div>`).join("");

  const linkCards = d.links.map((l, i) => {
    const m = state.mentions[l.mention_id];
    const target = l.column ? `${l.table}.${l.column}` : `${l.table}（整张表）`;
    const ev = l.evidence.map((e) => {
      if (e.kind === "sample" && e.values && e.values.length) {
        const max = Math.max(...e.values.map((v) => v.count), 1);
        const bars = e.values.slice(0, 12).map((v) => {
          const hit = l.stored_value !== null && String(v.value) === String(l.stored_value);
          return `<span class="${hit ? "hit" : ""}">${esc(fmtVal(v.value))}</span><span class="bar"><span style="width:${(100 * v.count / max).toFixed(1)}%"></span></span><span>${v.count.toLocaleString()}</span>`;
        }).join("");
        return `<li class="sample">${esc(e.text)}<div class="bars">${bars}</div></li>`;
      }
      const zero = e.kind === "count" && /0 行/.test(e.text) ? " zero" : "";
      return `<li class="${e.kind}${zero}">${esc(e.text)}</li>`;
    }).join("");
    const rej = l.rejected.map((r) => `<li class="rejected">没选 <code>${esc(r.table)}${r.column ? "." + esc(r.column) : ""}</code>：${esc(r.reason)}</li>`).join("");
    return `
      <div class="link" data-link="${i}">
        <div class="link-head">${chip(m) || `<code>${esc(l.mention_id)}</code>`}<span class="arrow">→</span><code>${esc(target)}</code>
          ${l.stored_value !== null && l.stored_value !== undefined ? `<span>库里存为 <code>${esc(fmtVal(l.stored_value))}</code></span>` : ""}</div>
        <ul class="ev">${ev}${rej}</ul>
      </div>`;
  }).join("");

  const anyInferred = d.joins.some((j) => j.source === "inferred");
  body.innerHTML = `
    <div class="graph"><svg></svg>
      <div class="g-mentions">${mentionsHtml}</div>
      <div class="g-tables">${tablesHtml}</div>
    </div>
    <div class="legend"><span>彩色线：片段 → 列（光点是数据流向）</span><span>灰色线：表之间的连接（外键）</span>${anyInferred ? "<span>灰色虚线：模型推断的连接</span>" : ""}<span>划掉的列：考虑过但没选</span></div>
    <h3>依据</h3>
    <div class="links">${linkCards}</div>`;

  wireMentions(body);
  const graph = $(".graph", body);
  const draw = () => drawGraph(graph, d);
  requestAnimationFrame(draw);
  window.onresize = draw;

  // hover a chip or a link card: light up its lines and its column
  body.querySelectorAll(".g-mentions .chip").forEach((el) => {
    const id = /** @type {HTMLElement} */ (el).dataset.m || "";
    el.addEventListener("mouseenter", () => hotLink(body, d, id));
    el.addEventListener("mouseleave", () => hotLink(body, d, null));
  });
  body.querySelectorAll(".link").forEach((el) => {
    const l = d.links[Number(/** @type {HTMLElement} */ (el).dataset.link)];
    el.addEventListener("mouseenter", () => hotLink(body, d, l.mention_id));
    el.addEventListener("mouseleave", () => hotLink(body, d, null));
  });
}

/** Tables in join order (walk the join path), the rest after. @param {LinkPayload} d */
function chainOrder(d) {
  const names = d.tables.map((t) => t.name);
  /** @type {Record<string, string[]>} */ const adj = {};
  for (const j of d.joins) {
    (adj[j.left.table] ||= []).push(j.right.table);
    (adj[j.right.table] ||= []).push(j.left.table);
  }
  const first = d.links.length ? d.links[0].table : names[0];
  const ends = names.filter((n) => (adj[n] || []).length === 1);
  let start = ends.length ? ends.reduce((best, n) => (dist(adj, first, n) < dist(adj, first, best) ? n : best), ends[0]) : first;
  const seen = new Set(), order = [];
  const walk = (/** @type {string} */ n) => { if (seen.has(n) || !names.includes(n)) return; seen.add(n); order.push(n); (adj[n] || []).forEach(walk); };
  walk(start);
  names.forEach((n) => { if (!seen.has(n)) order.push(n); });
  return order.map((n) => /** @type {any} */ (d.tables.find((t) => t.name === n)));
}

/** @param {Record<string, string[]>} adj @param {string} a @param {string} b */
function dist(adj, a, b) {
  const q = [[a, 0]], seen = new Set([a]);
  while (q.length) {
    const [n, k] = /** @type {[string, number]} */ (q.shift());
    if (n === b) return k;
    for (const x of adj[n] || []) if (!seen.has(x)) { seen.add(x); q.push([x, k + 1]); }
  }
  return 1e9;
}

/** @param {HTMLElement} graph @param {LinkPayload} d */
function drawGraph(graph, d) {
  const svg = /** @type {SVGSVGElement} */ (/** @type {unknown} */ ($("svg", graph)));
  const box = graph.getBoundingClientRect();
  /** @param {Element|null} el @param {"l"|"r"} side */
  const pt = (el, side) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: (side === "l" ? r.left : r.right) - box.left, y: r.top + r.height / 2 - box.top };
  };
  const target = (/** @type {string} */ t, /** @type {string|null} */ c) =>
    graph.querySelector(`[data-ref="${CSS.escape(c ? `${t}.${c}` : t)}"]`);
  // 第一次画时逐根画出线，之后（窗口缩放重画）直接显示
  const first = !graph.dataset.drawn;
  graph.dataset.drawn = "1";
  const delay = (/** @type {number} */ k) => (first ? `animation-delay:${(0.5 + k * 0.35).toFixed(2)}s;` : "");
  let paths = "", k = 0;
  d.links.forEach((l, i) => {
    const m = state.mentions[l.mention_id];
    const a = pt(graph.querySelector(`.g-mentions [data-m="${CSS.escape(l.mention_id)}"]`), "r");
    const b = pt(target(l.table, l.column), "l");
    if (!a || !b || !m) return;
    const mid = (a.x + b.x) / 2;
    const geo = `d="M${a.x},${a.y} C${mid},${a.y} ${mid},${b.y} ${b.x - 2},${b.y}"`;
    const flowDelay = first ? `animation-delay:0s,${(1.2 + k * 0.35).toFixed(2)}s;` : "";
    paths += `<path class="mlink draw" pathLength="1" data-m="${esc(l.mention_id)}" data-i="${i}" style="stroke:var(--k-${m.kind});color:var(--k-${m.kind});${delay(k)}" ${geo}/>`;
    paths += `<path class="mlink flow" data-m="${esc(l.mention_id)}" style="stroke:var(--k-${m.kind});${flowDelay}" ${geo}/>`;
    k++;
  });
  d.joins.forEach((j, i) => {
    const a = pt(target(j.left.table, j.left.column), "r");
    const b = pt(target(j.right.table, j.right.column), "r");
    if (!a || !b) return;
    const bulge = 26 + 10 * (i % 3);
    const x = Math.max(a.x, b.x);
    const inferred = j.source === "inferred";
    paths += `<path class="join ${inferred ? "inferred" : "draw"}" ${inferred ? "" : 'pathLength="1"'} style="${delay(k++)}" d="M${a.x},${a.y} C${x + bulge},${a.y} ${x + bulge},${b.y} ${b.x},${b.y}"/>`;
  });
  svg.classList.toggle("anim", first);
  svg.setAttribute("viewBox", `0 0 ${box.width} ${box.height}`);
  svg.innerHTML = paths;
}

/** @param {HTMLElement} body @param {LinkPayload} d @param {string|null} id */
function hotLink(body, d, id) {
  body.querySelectorAll(".graph path.mlink").forEach((p) => {
    const mine = id !== null && /** @type {SVGElement} */ (p).dataset.m === id;
    p.classList.toggle("hot", mine);
    p.classList.toggle("dim", id !== null && !mine);
  });
  body.querySelectorAll(".col.on, .tbl-head.on").forEach((el) => el.classList.remove("on"));
  body.querySelectorAll(".link").forEach((el) => el.classList.toggle("on", id !== null && d.links[Number(/** @type {HTMLElement} */ (el).dataset.link)].mention_id === id));
  if (id === null) return;
  for (const l of d.links) {
    if (l.mention_id !== id) continue;
    const el = body.querySelector(`[data-ref="${CSS.escape(l.column ? `${l.table}.${l.column}` : l.table)}"]`);
    if (el) el.classList.add("on");
  }
}

// ---------------------------------------------------------------- stage 3

/** @param {HTMLElement} body @param {PlanPayload} d */
function renderPlan(body, d) {
  d.clauses.forEach((c, i) => { state.clauses[c.id] = { clause: c, color: CLAUSE_COLORS[i % CLAUSE_COLORS.length] }; });

  const fromJoin = d.clauses.filter((c) => c.kind === "from" || c.kind === "join");
  let path = "";
  for (const c of fromJoin) {
    const table = (c.sql.match(/(?:FROM|JOIN)\s+([`"\[]?[\w.]+[`"\]]?)/i) || [])[1] || c.sql;
    const on = (c.sql.match(/\bON\b\s+(.*)$/is) || [])[1];
    if (c.kind === "join") path += `<span class="arr">→</span>${on ? `<span class="on">${esc(on)}</span><span class="arr">→</span>` : ""}`;
    path += `<span class="t" data-c="${esc(c.id)}" title="${esc(c.explain)}">${esc(table.replace(/[`"\[\]]/g, ""))}</span>`;
  }

  let n = 0;
  /** @type {Record<string, number>} */ const perKind = {};
  const card = (/** @type {Clause} */ c) => {
    const [cc, cbg] = state.clauses[c.id].color;
    const from = c.mention_ids.map((id) => chip(state.mentions[id])).join("") || '<span class="muted">（不直接来自原句）</span>';
    perKind[c.kind] = (perKind[c.kind] || 0) + 1;
    const cid = `${CLAUSE_CODE[c.kind] || "CLS"}-${String(perKind[c.kind]).padStart(2, "0")}`;
    return `<div class="card" data-c="${esc(c.id)}" style="--cc:${cc};--cbg:${cbg};--i:${n++}">
      <div class="kind"><span class="cid">${cid}</span>${CLAUSE_LABEL[c.kind]}</div><code>${esc(c.sql)}</code><div>${esc(c.explain)}</div>
      <div class="from">来自：${from}</div></div>`;
  };

  const phases = [{ title: "从哪里取数据", kinds: ["from", "join"] }, ...PHASES].map((p) => {
    const cs = d.clauses.filter((c) => p.kinds.includes(c.kind));
    return cs.length ? `<h3>${p.title}</h3>${p.kinds[0] === "from" && path ? `<div class="path phase">${path}</div>` : ""}<div class="cards">${cs.map(card).join("")}</div>` : "";
  }).join("");

  body.innerHTML = phases + '<p class="muted" style="font-size:.88rem;margin-top:10px">点卡片里的彩色片段，会在上方原句中闪一下它的位置。</p>';
  wireMentions(body);
}

// ---------------------------------------------------------------- stage 4

/** @param {HTMLElement} body @param {SqlPayload} d */
function renderSql(body, d) {
  const sqlHtml = d.parts.map((p, i) => {
    const id = p.clause_ids.find((x) => state.clauses[x]);
    if (!id) return `<span class="p" data-i="${i}" style="--i:${i}">${esc(p.text)}</span>`;
    const [cc, cbg] = state.clauses[id].color;
    return `<span class="p c" data-i="${i}" style="--cc:${cc};--cbg:${cbg};--i:${i}">${esc(p.text)}</span>`;
  }).join("");

  const attempts = d.attempts.length > 1 || d.attempts.some((a) => a.outcome !== "ok")
    ? `<h3>试了 ${d.attempts.length} 次</h3><ol class="attempts">${d.attempts.map((a, i) => `<li class="${a.outcome}"><b>第 ${i + 1} 次</b>（${{ ok: "成功", error: "报错", empty: "没有结果", suspicious: "结果可疑" }[a.outcome]}）：${esc(a.note)}<pre>${esc(a.sql)}</pre></li>`).join("")}</ol>`
    : "";
  const checks = d.checks.length ? `<h3>模型自己做的检查</h3><ul class="checks">${d.checks.map((c) => `<li class="${c.passed ? "ok" : "no"}">${esc(c.text)}</li>`).join("")}</ul>` : "";

  let gold = "";
  if (d.gold) {
    gold = `<div class="verdict ${d.gold.match ? "ok" : "no"}" style="animation-delay:${(0.4 + d.parts.length * 0.09).toFixed(2)}s">
        <span class="big">${d.gold.match ? "TARGET MATCH" : "MISMATCH"}</span>
        <span class="cn">${d.gold.match ? "✓ 与标准答案一致" : "✗ 与标准答案不一致"}</span>
        <span class="note">${esc(d.gold.note)}</span></div>
      <details class="gold"><summary>看标准答案的 SQL 和结果</summary><pre>${esc(d.gold.sql)}</pre>${resultTable(d.gold.result)}</details>`;
  }

  body.innerHTML = `
    <h3>最终 SQL（颜色对应第 3 步的条件卡片，鼠标移上去看来源）</h3>
    <div class="term"><div class="term-bar"><i></i><i></i><i></i><span>LAUNCH TERMINAL · ${esc(state.task?.db_id || "")}</span></div><pre class="sql">${sqlHtml}</pre></div>
    <p class="hover-note"></p>
    ${attempts}
    ${checks}
    <h3>执行结果</h3>
    ${resultTable(d.result)}
    ${gold}`;

  const note = $(".hover-note", body);
  body.querySelectorAll("pre.sql .p.c").forEach((el) => {
    const part = d.parts[Number(/** @type {HTMLElement} */ (el).dataset.i)];
    const ids = part.clause_ids.filter((x) => state.clauses[x]);
    const mids = ids.flatMap((x) => state.clauses[x].clause.mention_ids);
    el.addEventListener("mouseenter", () => {
      el.classList.add("hot");
      note.innerHTML = ids.map((x) => {
        const c = state.clauses[x].clause;
        const src = c.mention_ids.map((m) => state.mentions[m] ? `“${esc(state.mentions[m].text)}”` : "").filter(Boolean).join("、");
        return `${CLAUSE_LABEL[c.kind]}：${esc(c.explain)}${src ? `　← 来自原句 ${src}` : ""}`;
      }).join("；");
      focusMentions(mids, true);
      ids.forEach((x) => document.querySelector(`#stage-plan .card[data-c="${CSS.escape(x)}"]`)?.classList.add("hot"));
    });
    el.addEventListener("mouseleave", () => {
      el.classList.remove("hot");
      note.textContent = "";
      focusMentions(mids, false);
      document.querySelectorAll("#stage-plan .card.hot").forEach((c) => c.classList.remove("hot"));
    });
  });
}

/** @param {ExecResult} r */
function resultTable(r) {
  if (r.error) return `<p class="error">执行出错：${esc(r.error)}</p>`;
  if (!r.columns.length) return '<p class="muted">没有返回列。</p>';
  const head = r.columns.map((c) => `<th>${esc(c)}</th>`).join("");
  const rows = r.rows.map((row) => `<tr>${row.map((v) => `<td>${v === null ? '<span class="muted">NULL</span>' : esc(v)}</td>`).join("")}</tr>`).join("");
  const info = `共 ${r.row_count.toLocaleString()} 行${r.truncated ? `，只显示前 ${r.rows.length} 行` : ""} · ${fmtMs(r.elapsed_ms)}`;
  return `<div class="result-wrap"><table class="grid"><thead><tr>${head}</tr></thead><tbody>${rows || `<tr><td colspan="${r.columns.length}" class="muted">（0 行）</td></tr>`}</tbody></table></div><p class="muted" style="font-size:.85rem;margin:4px 0 0">${info}</p>`;
}

// ---------------------------------------------------------------- running

function setRunning(/** @type {boolean} */ on) {
  state.running = on;
  $("#start").toggleAttribute("disabled", on || !(state.meta && state.meta.live));
  $("#demo").toggleAttribute("disabled", on);
  $("#stop").hidden = !on;
  if (!on) $("#next").hidden = true;
}

async function startLive() {
  const params = new URLSearchParams();
  if ($(".tab.on").dataset.tab === "bank") {
    const id = /** @type {HTMLSelectElement} */ ($("#bank-q")).value;
    if (!id) return status("先选一道题");
    params.set("question_id", id);
  } else {
    const q = /** @type {HTMLInputElement} */ ($("#own-q")).value.trim();
    if (!q) return status("先输入问题");
    params.set("db_id", /** @type {HTMLSelectElement} */ ($("#own-db")).value);
    params.set("question", q);
    params.set("evidence", /** @type {HTMLInputElement} */ ($("#own-e")).value.trim());
  }
  const abort = new AbortController();
  state.abort = abort;
  setRunning(true);
  status("已开始，模型在做题…");
  try {
    const res = await fetch(`/api/run?${params}`, { signal: abort.signal });
    if (!res.ok || !res.body) {
      const err = await res.json().catch(() => ({ error: res.statusText }));
      throw new Error(err.error || res.statusText);
    }
    // read the SSE stream by hand, so a closed stream never reconnects and starts a second run
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "", finished = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, cut); buf = buf.slice(cut + 2);
        const data = block.split("\n").filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trimStart()).join("\n");
        if (!data) continue;
        const ev = /** @type {RunEvent} */ (JSON.parse(data));
        handle(ev);
        if (ev.type === "run_finished") finished = true;
      }
    }
    status(finished ? "" : "连接中断了，结果可能不完整");
  } catch (e) {
    status(abort.signal.aborted ? "已停止" : `没能开始：${/** @type {Error} */ (e).message}`);
  } finally {
    state.abort = null;
    setRunning(false);
  }
}

async function startDemo() {
  setRunning(true);
  status("");
  let events;
  try {
    const text = await (await fetch("/fixtures/demo_run.jsonl", { cache: "no-store" })).text();
    events = text.split("\n").filter(Boolean).map((l) => /** @type {RunEvent} */ (JSON.parse(l)));
  } catch (e) {
    status("读不到示例数据 fixtures/demo_run.jsonl");
    return setRunning(false);
  }
  const abort = new AbortController();
  state.abort = abort;
  const stepwise = /** @type {HTMLInputElement} */ ($("#stepwise")).checked;
  const sleep = (/** @type {number} */ ms) => new Promise((r) => setTimeout(r, ms));
  try {
    let first = true;
    for (const ev of events) {
      if (abort.signal.aborted) break;
      if (ev.type === "stage_started") {
        if (stepwise && !first) {
          $("#next").hidden = false;
          status("点“下一步”继续");
          await new Promise((r) => { state.waitNext = () => r(undefined); });
          $("#next").hidden = true;
          status("");
          if (abort.signal.aborted) break;
        }
        first = false;
        await sleep(400);
      } else if (ev.type === "stage_trace") await sleep(450);
      else if (ev.type === "stage_completed") await sleep(700);
      handle(ev);
    }
    if (abort.signal.aborted) { handle({ type: "run_finished", run_id: "demo", seq: 0, status: "cancelled", elapsed_ms: 0, usage: null }); }
  } finally {
    state.abort = null; state.waitNext = null;
    setRunning(false);
  }
}

function status(/** @type {string} */ text) { $("#status").textContent = text; }

// ---------------------------------------------------------------- page setup

/** @type {QuestionList} */
let bank = { questions: [], databases: [] };

function fillQuestions() {
  const db = /** @type {HTMLSelectElement} */ ($("#bank-db")).value;
  const qs = bank.questions.filter((q) => !db || q.db_id === db);
  $("#bank-q").innerHTML = qs.map((q) => `<option value="${esc(q.id)}">${esc(q.id)} · ${esc(q.db_id)} · ${esc(q.question.length > 110 ? q.question.slice(0, 110) + "…" : q.question)}</option>`).join("")
    || '<option value="">（没有题目）</option>';
}

async function init() {
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
    document.querySelectorAll(".pane").forEach((p) => { /** @type {HTMLElement} */ (p).hidden = /** @type {HTMLElement} */ (p).dataset.pane !== /** @type {HTMLElement} */ (t).dataset.tab; });
  }));
  $("#start").addEventListener("click", startLive);
  $("#demo").addEventListener("click", startDemo);
  $("#stop").addEventListener("click", () => { state.abort?.abort(); state.waitNext?.(); });
  $("#next").addEventListener("click", () => state.waitNext?.());
  // 翻页笔一般发送 PageDown；也可以用 → 或 N
  document.addEventListener("keydown", (e) => {
    const t = /** @type {HTMLElement} */ (e.target);
    if (t && /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return;
    if (["ArrowRight", "PageDown", "n", "N"].includes(e.key) && state.waitNext && !$("#next").hidden) {
      e.preventDefault();
      state.waitNext();
    }
  });
  $("#bank-db").addEventListener("change", fillQuestions);
  const boot = $("#boot");
  boot.addEventListener("click", () => boot.classList.add("gone"));
  boot.addEventListener("animationend", (e) => { if (e.animationName === "boot-out") boot.classList.add("gone"); });
  const tick = () => { $("#clock").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false }); };
  tick(); setInterval(tick, 1000);

  try {
    state.meta = /** @type {Meta} */ (await (await fetch("/api/meta")).json());
    bank = /** @type {QuestionList} */ (await (await fetch("/api/questions")).json());
  } catch {
    state.meta = { live: false, live_reason: "没有连上后端，只能看示例", model: null, data: false, data_reason: null };
  }
  if (!bank.questions.length) {
    // 没有后端数据时，用示例题目占位，方便看界面
    try { bank = await (await fetch("/fixtures/questions.json")).json(); } catch { /* keep empty */ }
  }
  const dbs = bank.databases.map((d) => `<option>${esc(d)}</option>`).join("");
  $("#bank-db").insertAdjacentHTML("beforeend", dbs);
  $("#own-db").innerHTML = dbs;
  fillQuestions();
  setRunning(false);
  const m = /** @type {Meta} */ (state.meta);
  $("#light-data").className = `light ${m.data ? "on" : "warn"}`;
  $("#light-model").className = `light ${m.live ? "on" : "warn"}`;
  status(m.live ? `模型：${m.model}` : `现在只能看示例：${m.live_reason || "后端不能调用模型"}`);
}

init();
