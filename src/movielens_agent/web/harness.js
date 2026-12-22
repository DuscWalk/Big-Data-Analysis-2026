"use strict";
(() => {
  const count = n => n.toLocaleString("zh-CN");
  const pct = n => Number.isFinite(n) ? `${(100 * n).toFixed(2)}%` : "—";
  const fixed = (n, digits) => Number.isFinite(n) ? n.toFixed(digits) : "—";
  const names = {standard: "标准调用", ptc: "PTC"};
  const steps = ["模型调用", "服务器计算", "结果发回", "模型结论"];
  const buttons = [...document.querySelectorAll("[data-case]")];
  const caseName = id => document.querySelector(`[data-case="${id}"]`).querySelector("strong").textContent;
  let archive = {}, current, task = "2.2", stage = 0, timer, selected;

  const el = node;
  function svg(tag, attrs, text) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(label, click) {
    const node = el("button", label);
    node.type = "button";
    node.onclick = click;
    return node;
  }
  function detail(label, content) {
    const box = el("details");
    box.append(el("summary", label), content);
    return box;
  }
  function table(headers, rows) {
    const region = el("div", undefined, "table-scroll"), grid = el("table");
    const head = grid.createTHead().insertRow(), body = grid.createTBody();
    for (const title of headers) {
      const cell = el("th");
      cell.scope = "col";
      cell.append(title);
      head.append(cell);
    }
    for (const cells of rows) {
      const tr = body.insertRow();
      for (const value of cells) tr.insertCell().append(value);
    }
    region.append(grid);
    return region;
  }
  // Every value in a tooltip is also in a label or table on the page.
  function hint(node, text) {
    node.addEventListener("pointermove", event => {
      const box = $("tip");
      box.textContent = text;
      box.hidden = false;
      const {width, height} = box.getBoundingClientRect();
      box.style.left = `${Math.max(8, Math.min(event.clientX + 14, innerWidth - width - 8))}px`;
      box.style.top = `${event.clientY - height - 14 < 8 ? event.clientY + 18 : event.clientY - height - 14}px`;
    });
    node.addEventListener("pointerleave", () => { $("tip").hidden = true; });
    return node;
  }
  // Drop a label that does not fit its own mark instead of cropping it.
  function fit() {
    const over = node => node.scrollWidth > node.clientWidth + 1;
    for (const node of document.querySelectorAll(".clip.model, .token-bar i")) {
      const {full, brief} = node.dataset;
      node.classList.remove("tight");
      if (full) node.textContent = full;
      if (full && over(node)) node.textContent = brief;
      node.classList.toggle("tight", over(node));
    }
    for (const mark of document.querySelectorAll(".mark")) {
      const right = () => mark.offsetLeft + mark.offsetWidth > mark.parentElement.clientWidth;
      mark.textContent = mark.dataset.full;
      if (right() && mark.offsetWidth > mark.offsetLeft) mark.textContent = mark.dataset.brief;
      mark.classList.toggle("flip", right());
    }
  }
  const badge = (text, ok) => el("span", text, `badge${ok ? "" : " flag"}`);
  const genre = words.genre;
  const arms = () => [current.standard, current.ptc].filter(Boolean);
  const tokens = arm => arm.result.usage.total_tokens;
  const saving = pair => 1 - tokens(pair.ptc) / tokens(pair.standard);
  const isPca = () => task.startsWith("2.");
  const rows = () => arms()[0].result.rows;

  function totals() {
    const {standard, ptc} = current;
    const paired = standard && ptc;
    const max = Math.max(...arms().map(tokens)), less = paired && tokens(ptc) <= tokens(standard);
    $("headline").replaceChildren(
      el("p", paired ? `PTC ${less ? "节省" : "多用"} Token` : `${names[arms()[0].result.mode]}共用`),
      el("strong", paired ? pct(Math.abs(saving(current))) : count(max)),
      el("p", paired ? `共 ${count(Math.abs(tokens(standard) - tokens(ptc)))} 个` : "Token")
    );
    $("bars").replaceChildren();
    for (const arm of arms()) {
      const replies = arm.trace.filter(e => e.event === "response").map(e => e.usage);
      const later = replies.slice(1).reduce((sum, u) => sum + u.prompt_tokens, 0);
      const parts = [["first", "首轮输入", replies[0].prompt_tokens], ["later", "后续输入", later],
        ["output", "输出", arm.result.usage.completion_tokens]];
      const line = el("div", undefined, `token-row ${arm.result.mode}`);
      const track = el("div", undefined, "token-track"), bar = el("div", undefined, "token-bar");
      bar.style.width = `${100 * tokens(arm) / max}%`;
      bar.setAttribute("role", "img");
      bar.setAttribute("aria-label", `${names[arm.result.mode]}总 Token ${count(tokens(arm))}：${parts.map(p => `${p[1]} ${count(p[2])}`).join("，")}`);
      for (const [kind, label, value] of parts) {
        if (!value) continue;
        const part = hint(el("i", count(value), kind), `${count(value)} Token\n${names[arm.result.mode]} · ${label}`);
        part.style.flex = `${value} 0 0`;
        bar.append(part);
      }
      track.append(bar, el("strong", count(tokens(arm))));
      line.append(el("span", names[arm.result.mode]), track);
      $("bars").append(line);
    }
    const keys = el("div", undefined, "keys");
    for (const [kind, label] of [["first", "首轮输入（题目和说明）"], ["later", "后续输入（含发回的结果）"], ["output", "输出"]]) {
      const key = el("span");
      key.append(el("i", undefined, kind), label);
      keys.append(key);
    }
    $("bars").append(keys);
  }

  // Segments come straight from event timestamps; nothing is interpolated.
  function segments(arm) {
    const {trace} = arm, zero = Date.parse(trace[0].at), at = e => (Date.parse(e.at) - zero) / 1000;
    const clips = [], marks = [];
    let asked = 0, batch = null;
    for (const e of trace) {
      if (e.event !== "return") batch = null;
      if (e.event === "request") asked = at(e);
      if (e.event === "response") clips.push({kind: "model", stage: e.actions.length ? 0 : 3, from: asked, to: at(e), round: e.round, usage: e.usage});
      if (e.event === "evaluate") clips.push({kind: "evaluation", stage: 1, from: Math.max(0, at(e) - e.seconds), to: at(e), genre: e.genre, seconds: e.seconds});
      if (e.event === "return") {
        if (!batch) marks.push(batch = {at: at(e), bytes: 0, items: 0});
        batch.bytes += e.bytes;
        batch.items += 1;
      }
    }
    return {clips, marks, end: at(trace.at(-1))};
  }
  function timeline() {
    const tracks = arms().map(arm => ({arm, ...segments(arm)}));
    const span = Math.max(...tracks.map(t => t.end), .001);
    const tick = [.5, 1, 2, 5, 10, 20, 30, 60, 120, 300].find(n => span / n <= 8) || 600;
    const clock = el("div", undefined, "clock"), where = seconds => `${100 * seconds / span}%`;
    for (let t = 0; t <= span; t += tick) {
      const label = el("span", `${t} 秒`);
      label.style.left = where(t);
      label.classList.toggle("last", t > .95 * span);
      clock.append(label);
    }
    const box = $("timeline");
    box.replaceChildren(clock);
    for (const {arm, clips, marks, end} of tracks) {
      const mode = arm.result.mode, row = el("div", undefined, `track-row ${mode}`), track = el("div", undefined, "track");
      track.setAttribute("role", "img");
      track.setAttribute("aria-label", `${names[mode]}时间线，共 ${end.toFixed(1)} 秒：${arm.result.requests} 次模型请求，${arm.result.business_calls} 次计算，发回 ${count(arm.result.returned_bytes)} 字节`);
      for (const clip of clips) {
        const model = clip.kind === "model";
        const node = el("div", model ? `模型第 ${clip.round} 轮，输入 ${count(clip.usage.prompt_tokens)}` : "", `clip ${clip.kind}`);
        node.dataset.stage = clip.stage;
        if (model) Object.assign(node.dataset, {full: node.textContent, brief: `第 ${clip.round} 轮`});
        node.style.left = where(clip.from);
        node.style.width = where(clip.to - clip.from);
        hint(node, model ? `模型第 ${clip.round} 轮\n${(clip.to - clip.from).toFixed(2)} 秒，输入 ${count(clip.usage.prompt_tokens)}，输出 ${count(clip.usage.completion_tokens)} Token`
          : `计算${genre(clip.genre)}类\n${clip.seconds.toFixed(2)} 秒`);
        node.onclick = () => { stop(); step(clip.stage); };
        track.append(node);
      }
      for (const mark of marks) {
        const node = el("div", `发回 ${mark.items} 份结果，${count(mark.bytes)} 字节`, "mark");
        Object.assign(node.dataset, {stage: 2, full: node.textContent, brief: `${count(mark.bytes)} 字节`});
        node.style.left = where(mark.at);
        track.append(node);
      }
      const head = el("div", undefined, "playhead");
      head.dataset.stops = JSON.stringify(steps.map((_, i) => i === 2 ? marks.at(-1)?.at ?? end : Math.max(0, ...clips.filter(c => c.stage === i).map(c => c.to))).map(where));
      track.append(head);
      row.append(el("span", names[mode]), track);
      box.append(row);
    }
    box.append(el("p", "长条为模型，下方短线为服务器计算。时间只测了一次，含网络等待，不能用来比较速度。", "note"));
  }

  function formatAnswerError(code) {
    if (code === "invalid JSON") return "输出不是合法 JSON 数组（例如漏写外层 [ ]、行间逗号或夹杂多余文字）";
    if (code === "wrong row count") return "输出行数与应评估的电影类型数量不一致";
    const [g, field] = String(code).split(": ");
    if (field === "fields") return `${genre(g)}：字段集合与要求不一致`;
    if (field) return `${genre(g)}：${field} 数值与工具计算结果不一致`;
    return String(code);
  }
  function lane(arm) {
    const {trace, result} = arm, ptc = result.mode === "ptc", total = rows().length;
    const box = el("article", undefined, `lane ${result.mode}`), big = (value, unit) => {
      const line = el("p", undefined, "big"); line.append(el("strong", value, "figure"), el("span", unit)); return line;
    };
    box.append(el("h3", names[result.mode]));
    const responses = trace.filter(x => x.event === "response"), rejected = trace.filter(x => x.event === "rejected");
    if (rejected.length) box.append(el("p", `${rejected.length} 次调用因参数有误被退回，Token 已计入。`, "flag"));
    if (stage === 0) {
      const code = responses.flatMap(x => x.actions.map(action => action.function)).map(call => {
        if (call.name === "run_typescript") {
          try { return JSON.parse(call.arguments).source || call.arguments; } catch { return call.arguments; }
        }
        return `${call.name}(${call.arguments})`;
      });
      box.append(big(count(result.interface_calls), "次调用"));
      if (ptc) box.append(el("pre", code.join("\n")));
      else {
        const list = el("ul", undefined, "chips");
        for (const r of rows()) list.append(el("li", genre(r.genre)));
        box.append(list);
      }
    } else if (stage === 1) {
      const runs = segments(arm).clips.filter(c => c.kind === "evaluation");
      box.append(big(count(runs.length), "次计算"), ...(arms().length === 2 ? [el("p", "两种做法的计算量相同。")] : []),
        table(["电影类型", "开始（秒）", "用时（秒）"], runs.map(c => [genre(c.genre), c.from.toFixed(1), c.seconds.toFixed(2)])));
    } else if (stage === 2) {
      const returns = trace.filter(x => x.event === "return"), max = Math.max(...arms().map(a => a.result.returned_bytes)), bar = el("div", undefined, "volume");
      bar.style.width = `${100 * result.returned_bytes / max}%`;
      returns.forEach((e, i) => { const part = hint(el("i"), `第 ${i + 1} 份，${count(e.bytes)} 字节`); part.style.flex = `${e.bytes} 0 0`; bar.append(part); });
      const {candidates = [], audit = []} = current.reports[result.rows[0].genre];
      box.append(big(count(result.returned_bytes), "字节"), bar, el("p", ptc ? `${total} 行摘要，完整结果留在服务器。` :
        `${returns.length} 份完整结果，每份含 ${candidates.length} 种方案的指标和 ${audit.length} 人的抽查明细。`));
    } else {
      const values = u => [u.prompt_tokens, u.completion_tokens, u.total_tokens].map(count);
      const rawAnswer = typeof arm.answer === "string" ? arm.answer : JSON.stringify(arm.answer, null, 2);
      box.append(big(count(tokens(arm)), "Token"), el("p", result.answer_errors.length ? `模型结论有 ${result.answer_errors.length} 处与计算结果不一致：${result.answer_errors.map(formatAnswerError).join("；")}。` : "模型结论与计算结果一致。", result.answer_errors.length ? "flag" : undefined),
        table(["", "输入", "输出", "合计"], [...responses.map(r => [`第 ${r.round} 轮`, ...values(r.usage)]), ["合计", ...values(result.usage)]]),
        detail("查看模型原始输出", el("pre", rawAnswer)));
    }
    return box;
  }
  function stop() {
    clearInterval(timer);
    timer = null;
    $("play").textContent = "自动播放";
  }
  function step(index) {
    stage = index;
    $("position").textContent = `${index + 1} / ${steps.length}`;
    $("back").disabled = index === 0;
    $("next").disabled = index === steps.length - 1;
    [...$("stages").children].forEach((node, i) => node.setAttribute("aria-pressed", String(index === i)));
    for (const node of $("timeline").querySelectorAll("[data-stage]")) node.classList.toggle("on", Number(node.dataset.stage) === index);
    for (const head of $("timeline").querySelectorAll(".playhead")) head.style.left = JSON.parse(head.dataset.stops)[index];
    $("lanes").replaceChildren(...arms().map(lane));
    if ($("next").disabled) stop();
  }
  function records() {
    const {config} = arms()[0].request, item = current, name = caseName(task);
    const effort = config.reasoning_effort ? `（reasoning_effort=${config.reasoning_effort}）` : "";
    $("records").replaceChildren(`模型 ${config.model}${effort}，温度 ${config.temperature}，每轮输出上限 ${count(config.max_tokens)} Token。`,
      words.rawDownload("下载原始记录", `${name}-原始记录.json`, async () => item));
  }

  function pcaChart(candidates, chosen, width) {
    const height = 236, left = 44, right = 108, top = 12, bottom = 30;
    const x = i => left + i * (width - left - right) / (candidates.length - 1), y = v => top + (1 - v) * (height - top - bottom);
    const chart = svg("svg", {class: "chart", width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
      "aria-label": `各种维数的表现：${candidates.map(c => `${c.d} 维方差保留率 ${pct(c.variance)}，相近的人找回 ${pct(c.retention)}`).join("；")}`});
    const at = candidates.findIndex(c => c.d === chosen), slot = (width - left - right) / (candidates.length - 1);
    if (at >= 0) chart.append(svg("rect", {class: "chosen", x: x(at) - slot * .36, y: top, width: slot * .72, height: height - top - bottom, rx: 4}));
    for (const v of [0, .5, 1]) chart.append(svg("path", {class: "grid", d: `M${left} ${y(v)}H${width - right}`}), svg("text", {x: left - 8, y: y(v) + 5, "text-anchor": "end"}, `${v * 100}%`));
    chart.append(svg("path", {class: "threshold", d: `M${left} ${y(.8)}H${width - right}`}), svg("text", {class: "label", x: left + 4, y: y(.8) - 7}, "及格线 80%"));
    for (const [key, kind] of [["variance", "side"], ["retention", "main"]]) {
      chart.append(svg("path", {class: `line ${kind}`, d: candidates.map((c, i) => `${i ? "L" : "M"}${x(i)} ${y(c[key])}`).join("")}));
      candidates.forEach((c, i) => chart.append(svg("circle", {class: kind, cx: x(i), cy: y(c[key]), r: 5})));
    }
    const last = candidates.at(-1), end = width - right + 12;
    chart.append(svg("text", {class: "label", x: left - 8, y: height - 8, "text-anchor": "end"}, "维数"),
      svg("text", {class: "label", x: end, y: y(last.variance) + 3}, "方差保留率"), svg("text", {class: "label strong", x: end, y: Math.max(y(last.retention) + 8, y(last.variance) + 22)}, "找回相近的人"));
    candidates.forEach((c, i) => {
      chart.append(svg("text", {class: c.d === chosen ? "strong" : "", x: x(i), y: height - 8, "text-anchor": "middle"}, c.d));
      chart.append(hint(svg("rect", {class: "hit", x: x(i) - slot / 2, y: 0, width: slot, height}), `${c.d} 维${c.d === chosen ? "，选中" : ""}\n找回相近的人 ${pct(c.retention)}\n方差保留率 ${pct(c.variance)}\n还原误差 ${fixed(c.rmse, 4)}`));
    });
    return chart;
  }
  function kmeansChart(candidates, chosen, width) {
    const height = 200, top = 24, bottom = 30, slot = width / candidates.length, max = Math.max(...candidates.map(c => c.validation || 0), .001);
    const chart = svg("svg", {class: "chart", width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
      "aria-label": `各种分法的轮廓系数：${candidates.map(c => `${c.k} 群为 ${fixed(c.validation, 4)}`).join("，")}`});
    chart.append(svg("path", {class: "grid", d: `M0 ${height - bottom}H${width}`}));
    candidates.forEach((c, i) => {
      const tall = Math.max(0, c.validation || 0) / max * (height - top - bottom), mid = slot * (i + .5), base = height - bottom, w = 24;
      const kind = c.k === chosen;
      if (tall > 4) chart.append(svg("path", {fill: kind ? "#2a4bd7" : "#b9b6c3", d: `M${mid - w / 2} ${base}V${base - tall + 4}q0 -4 4 -4h${w - 8}q4 0 4 4V${base}Z`}));
      chart.append(svg("text", {class: kind ? "strong" : "", x: mid, y: base - tall - 7, "text-anchor": "middle"}, fixed(c.validation, 4)),
        svg("text", {class: kind ? "strong" : "", x: mid, y: height - 8, "text-anchor": "middle"}, `${c.k} 群`),
        hint(svg("rect", {class: "hit", x: slot * i, y: 0, width: slot, height}), `分成 ${c.k} 群${kind ? "，选中" : ""}\n${c.reason || `轮廓系数 ${fixed(c.validation, 4)}`}`));
    });
    return chart;
  }
  function drill(name, scroll) {
    selected = name;
    const panel = $("drill"), pca = isPca();
    const {summary: r, candidates = [], clusters = [], audit = []} = current.reports[name];
    const heading = el("div", undefined, "drill-heading");
    heading.append(el("h3", `${genre(name)}：${r.reason ? "无结果" : pca ? `压到 ${r.d} 维` : `分成 ${r.k} 群`}`),
      el("p", `训练 ${count(r.fit)} 人，验证 ${count(r.validation)} 人，测试 ${count(r.test)} 人`, "note"));
    panel.replaceChildren(heading);
    if (r.reason) panel.append(el("p", r.reason, "flag"));
    else {
      const inner = panel.clientWidth - 2 * parseFloat(getComputedStyle(panel).paddingLeft), width = Math.max(250, innerWidth > 900 ? (inner - 48) / 2 : inner);
      const cells = el("ol", undefined, `samples${pca ? "" : " wide"}`);
      for (const a of audit) {
        const flagged = pca ? a.fallback : a.check;
        cells.append(hint(el("li", pca ? a.kept : fixed(a.silhouette, 2).replace("-", "−"), flagged ? "flag" : undefined),
          pca ? `10 个相近的人里找回 ${a.kept} 个` : `在第 ${a.cluster + 1} 群，轮廓系数 ${fixed(a.silhouette, 3)}`));
      }
      const left = el("div"), right = el("div");
      if (pca) {
        left.append(el("h4", "维数选择"), el("p", "取两条线都超过 80% 的最小维数。", "note"), pcaChart(candidates, r.d, width),
          detail("具体数值", table(["维数", "方差保留率", "找回相近的人", "还原误差"], candidates.map(c => [c.d, pct(c.variance), pct(c.retention), fixed(c.rmse, 4)]))));
        const result = el("p", undefined, "big");
        result.append(el("strong", pct(r.test_retention), "figure"), el("span", "找回相近的人"), badge(r.status, r.status === "通过"));
        right.append(el("h4", "测试结果"), result, el("h4", `抽查 ${r.sampled} 人`), el("p", "每格一人，数字为 10 个相近的人中找回的人数。", "note"), cells,
          el("p", `${r.fallback} 人少于 8 个（红色），最少的找回 ${r.worst_kept} 个。`));
      } else {
        left.append(el("h4", "群数选择"), el("p", "取轮廓系数最高的分法，系数越高分得越开。", "note"), kmeansChart(candidates, r.k, width));
        const list = el("ul", undefined, "clusters");
        for (const c of clusters) {
          const item = el("li"), bar = el("i");
          bar.style.width = `${100 * c.share}%`;
          item.append(el("strong", `第 ${c.cluster + 1} 群`), el("span", `${count(c.count)} 人`), bar, el("p", `${Object.keys(c.top3).map(genre).join("、")}`, "note"));
          list.append(item);
        }
        left.append(el("h4", "各群人数和常看类型"), list);
        right.append(el("h4", `抽查 ${r.sampled} 人`), el("p", "每格为一人的轮廓系数，负数表示离另一群更近。", "note"), cells,
          el("p", r.check ? `${r.check} 人为负数（红色）。` : "没有负数。"));
      }
      const split = el("div", undefined, "split"); split.append(left, right); panel.append(split);
    }
    for (const btn of $("table").querySelectorAll("button")) {
      btn.closest("tr").classList.toggle("selected", btn.dataset.genre === selected);
      btn.setAttribute("aria-pressed", String(btn.dataset.genre === selected));
    }
    if (scroll) panel.scrollIntoView({block: "nearest"});
  }
  function evidence() {
    const list = rows(), pca = isPca();
    $("verdict").replaceChildren();
    if (arms().length === 2) {
      const matched = list.filter(r => current.standard.result.reports[r.genre] === current.ptc.result.reports[r.genre]).length;
      $("verdict").append(badge(matched === list.length ? "两种做法的计算结果一致" : `${list.length - matched} 类的计算结果不一致`, matched === list.length));
    }
    const accurate = arms().filter(a => !a.result.answer_errors.length).length;
    $("verdict").append(badge(accurate === arms().length ? "模型结论与计算结果一致" : `${arms().length - accurate} 份模型结论校验未通过（详见上方「模型结论」）`, accurate === arms().length));
    if (pca) {
      const passed = list.filter(r => r.status === "通过").length;
      $("verdict").append(badge(`${list.length} 类中 ${passed} 类达标`, passed === list.length));
    }
    const fields = pca ? ["维数", "压缩率", "找回相近的人", "还原误差", "找回不足 8 个的人", "结论"] : ["群数", "验证轮廓系数", "测试轮廓系数", "到群中心的距离", "负系数人数", "最低轮廓系数"];
    const body = list.map(r => {
      const values = pca ? [r.d ?? "—", pct(r.compression), pct(r.test_retention), fixed(r.test_rmse, 4), r.reason ? "—" : `${r.fallback} / ${r.sampled}`, badge(r.status, r.status === "通过")]
        : [r.k ?? "—", fixed(r.validation_silhouette, 4), fixed(r.test_silhouette, 4), fixed(r.test_msd, 4), r.reason ? "—" : `${r.check} / ${r.sampled}`, fixed(r.worst_silhouette, 4)];
      const pick = button(genre(r.genre), () => drill(r.genre, true)); pick.dataset.genre = r.genre;
      return [pick, count(r.test), ...values];
    });
    $("table").replaceChildren(table(["电影类型", "测试人数", ...fields], body));
    for (const tr of $("table").querySelectorAll("tbody tr")) tr.onclick = event => { if (event.target.tagName !== "BUTTON") tr.querySelector("button").click(); };
    drill((list.find(r => r.status === "需复核") || list[0]).genre, false);
  }
  function renderPrompts() {
    const first = arms()[0];
    const prompt = first?.request?.prompt || [];
    const sys = prompt.find(m => m.role === "system")?.content || "";
    const usr = prompt.find(m => m.role === "user")?.content || "";
    const grid = el("div", undefined, "prompt-grid");
    const makeCard = (title, text, cls = "") => {
      const card = el("article", undefined, `prompt-card${cls ? " " + cls : ""}`);
      card.append(el("h3", title), el("p", text));
      return card;
    };
    if (sys) grid.append(makeCard("系统提示词（System Prompt）", sys));
    if (usr) grid.append(makeCard(`用户提示词（${caseName(task)}）`, usr));
    const tools = el("div", undefined, "prompt-tools");
    for (const arm of arms()) {
      const fn = arm.request?.tool?.function;
      if (!fn) continue;
      const isPtc = arm.result.mode === "ptc";
      tools.append(makeCard(`${names[arm.result.mode]}工具：${fn.name}`, fn.description || "", isPtc ? "ptc" : ""));
    }
    if (tools.childElementCount) grid.append(tools);
    $("prompt-body").replaceChildren(grid);
  }
  function show(id, item = archive[id], sourceLabel = null) {
    stop();
    task = id;
    current = item;
    const historical = current === archive[id];
    buttons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.case === id)));
    $("all").hidden = !historical;
    $("source").textContent = historical ? "报告基准" : (sourceLabel || "本次运行，已完成");
    $("notice").textContent = historical ? "第 35 组的正式实验记录（对应提交报告 35.pdf）。" : "";
    $("lab").hidden = false;
    totals();
    timeline();
    step(0);
    records();
    renderPrompts();
    evidence();
    fit();
  }
  function savings(visible) {
    for (const b of buttons) {
      const item = visible && archive[b.dataset.case];
      const s = item ? saving(item) : 0;
      b.querySelector(".case-saving").textContent = item ? (s >= 0 ? `省 ${(100 * s).toFixed(0)}%` : `多 ${(100 * -s).toFixed(0)}%`) : "";
    }
  }
  function overview() {
    let base = 0, ptc = 0;
    const max = Math.max(...Object.values(archive).flatMap(item => [tokens(item.standard), tokens(item.ptc)]));
    const values = buttons.map(b => {
      const id = b.dataset.case, item = archive[id], pair = el("div", undefined, "pair");
      base += tokens(item.standard);
      ptc += tokens(item.ptc);
      for (const mode of ["standard", "ptc"]) {
        const bar = hint(el("i", undefined, mode), `${count(tokens(item[mode]))} Token\n${caseName(id)}，${names[mode]}`);
        bar.style.width = `${100 * tokens(item[mode]) / max}%`;
        pair.append(bar);
      }
      return [button(caseName(id), () => { b.click(); $("cases").scrollIntoView({block: "center"}); }), pair, count(tokens(item.standard)), count(tokens(item.ptc)), el("span", pct(saving(item)), "saving")];
    });
    values.push(["合计", "", count(base), count(ptc), el("span", pct(1 - ptc / base), "saving")]);
    $("overview").replaceChildren(table(["题目", "", el("span", "标准调用", "th-key standard"), el("span", "PTC", "th-key ptc"), "PTC 节省"], values),
      el("p", "单位 Token。每种情况只运行了一次。", "note"));
  }
  function download() {
    const keys = [...new Set(rows().flatMap(Object.keys))];
    const lines = [keys, ...rows().map(row => keys.map(k => row[k] ?? ""))];
    const csv = lines.map(line => line.map(v => `"${String(v).replaceAll('"', '""')}"`).join(",")).join("\r\n");
    const a = el("a");
    a.href = URL.createObjectURL(new Blob(["﻿", csv], {type: "text/csv;charset=utf-8"}));
    a.download = `${caseName(task)}-${current === archive[task] ? "报告基准" : "现场结果"}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  let loading;
  function loadArchive() {
    if (!loading) loading = fetch("/static/harness-archive.json").then(response => {
      if (!response.ok) throw Error("archive");
      return response.json();
    }).then(data => {
      archive = data;
      overview();
    }).catch(error => { loading = null; throw error; });
    return loading;
  }
  function init() {
    $("stages").append(...steps.map((text, i) => button(text, () => { stop(); step(i); })));
    $("back").onclick = () => { stop(); step(stage - 1); };
    $("next").onclick = () => { stop(); step(stage + 1); };
    $("play").onclick = () => {
      if (timer) return stop();
      if (stage === steps.length - 1) step(0);
      $("play").textContent = "暂停";
      timer = setInterval(() => step(stage + 1), 5500);
    };
    $("csv").onclick = download;
    let width = innerWidth, pending;
    addEventListener("resize", () => {
      if (innerWidth === width || !current) return;
      width = innerWidth;
      cancelAnimationFrame(pending);
      pending = requestAnimationFrame(() => { if (!$("lab").hidden) { fit(); drill(selected, false); } });
    });
    window.harnessCloud({buttons, show, stop, loadArchive, savings});
  }
  init();
})();
