"use strict";
(() => {
  const count = n => n.toLocaleString("zh-CN");
  const pct = n => Number.isFinite(n) ? `${(100 * n).toFixed(2)}%` : "—";
  const fixed = (n, digits) => Number.isFinite(n) ? n.toFixed(digits) : "—";
  const names = {standard: "标准调用", ptc: "PTC"};
  const steps = ["模型提要求", "服务器计算", "结果送回", "写出结论"];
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
    const max = Math.max(...arms().map(tokens));
    $("headline").replaceChildren(
      el("p", paired ? "PTC 少用了" : `${names[arms()[0].result.mode]}一共用了`),
      el("strong", paired ? pct(saving(current)) : count(max)),
      el("p", paired ? `的 Token，也就是 ${count(tokens(standard) - tokens(ptc))} 个` : "个 Token")
    );
    $("bars").replaceChildren();
    for (const arm of arms()) {
      const replies = arm.trace.filter(e => e.event === "response").map(e => e.usage);
      const later = replies.slice(1).reduce((sum, u) => sum + u.prompt_tokens, 0);
      const parts = [["first", "第一轮读的", replies[0].prompt_tokens], ["later", "之后每轮读的", later],
        ["output", "模型写的", arm.result.usage.completion_tokens]];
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
    for (const [kind, label] of [["first", "第一轮读的：题目和说明"], ["later", "之后读的：再加上送回来的结果"], ["output", "模型写的"]]) {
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
      track.setAttribute("aria-label", `${names[mode]}时间线，共 ${end.toFixed(1)} 秒：${arm.result.requests} 次模型请求，${arm.result.business_calls} 次计算，送回 ${count(arm.result.returned_bytes)} 字节`);
      for (const clip of clips) {
        const model = clip.kind === "model";
        const node = el("div", model ? `模型第 ${clip.round} 轮，读 ${count(clip.usage.prompt_tokens)}` : "", `clip ${clip.kind}`);
        node.dataset.stage = clip.stage;
        if (model) Object.assign(node.dataset, {full: node.textContent, brief: `第 ${clip.round} 轮`});
        node.style.left = where(clip.from);
        node.style.width = where(clip.to - clip.from);
        hint(node, model ? `模型第 ${clip.round} 轮\n${(clip.to - clip.from).toFixed(2)} 秒，读 ${count(clip.usage.prompt_tokens)}，写 ${count(clip.usage.completion_tokens)} Token`
          : `计算${genre(clip.genre)}类\n${clip.seconds.toFixed(2)} 秒`);
        node.onclick = () => { stop(); step(clip.stage); };
        track.append(node);
      }
      for (const mark of marks) {
        const node = el("div", `送回 ${mark.items} 份结果，${count(mark.bytes)} 字节`, "mark");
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
    box.append(el("p", "长条是模型在思考，下面的短线是服务器在计算。时间只测了一次，还包含网络等待，不能用来比快慢。", "note"));
  }

  function lane(arm) {
    const {trace, result} = arm, ptc = result.mode === "ptc", total = rows().length;
    const box = el("article", undefined, `lane ${result.mode}`), big = (value, unit) => {
      const line = el("p", undefined, "big"); line.append(el("strong", value, "figure"), el("span", unit)); return line;
    };
    box.append(el("h3", names[result.mode]));
    const responses = trace.filter(x => x.event === "response"), rejected = trace.filter(x => x.event === "rejected");
    if (rejected.length) box.append(el("p", `有 ${rejected.length} 次要求不合格被退回，用掉的 Token 也算在内。`, "flag"));
    if (stage === 0) {
      const code = responses.flatMap(x => x.actions.map(action => action.function)).map(call => {
        if (call.name === "run_typescript") {
          try { return JSON.parse(call.arguments).source || call.arguments; } catch { return call.arguments; }
        }
        return `${call.name}(${call.arguments})`;
      });
      box.append(big(count(result.interface_calls), ptc ? "次，交来一段程序" : "次单独的要求"),
        el("p", ptc ? "循环写在程序里，由服务器照着跑。" : total > 1 ? "每种电影都单独要一次结果。" : "直接要这一类的结果。"));
      if (ptc) box.append(el("pre", code.join("\n")));
      else {
        const list = el("ul", undefined, "chips");
        for (const r of rows()) list.append(el("li", genre(r.genre)));
        box.append(list);
      }
    } else if (stage === 1) {
      const runs = segments(arm).clips.filter(c => c.kind === "evaluation");
      box.append(big(count(runs.length), "次计算"), el("p", "两种做法的计算量一样，PTC 省的不是这一步。"),
        table(["电影类型", "第几秒开始", "用了几秒"], runs.map(c => [genre(c.genre), c.from.toFixed(1), c.seconds.toFixed(2)])));
    } else if (stage === 2) {
      const returns = trace.filter(x => x.event === "return"), max = Math.max(...arms().map(a => a.result.returned_bytes)), bar = el("div", undefined, "volume");
      bar.style.width = `${100 * result.returned_bytes / max}%`;
      returns.forEach((e, i) => { const part = hint(el("i"), `第 ${i + 1} 份，${count(e.bytes)} 字节`); part.style.flex = `${e.bytes} 0 0`; bar.append(part); });
      const {candidates = [], audit = []} = current.reports[result.rows[0].genre];
      box.append(big(count(result.returned_bytes), "字节"), bar, el("p", ptc ? `只有 ${total} 行摘要，完整结果留在服务器上。` :
        `${returns.length} 份完整结果，每份都带着 ${candidates.length} 种方案的比较和 ${audit.length} 个人的抽查明细，模型要全部读完。`));
    } else {
      const values = u => [u.prompt_tokens, u.completion_tokens, u.total_tokens].map(count);
      box.append(big(count(tokens(arm)), "个 Token"), el("p", result.answer_errors.length ? `模型写的结论有 ${result.answer_errors.length} 处对不上。` : "模型写的结论和算出来的结果逐项一致。", result.answer_errors.length ? "flag" : undefined),
        table(["", "读", "写", "合计"], [...responses.map(r => [`第 ${r.round} 轮`, ...values(r.usage)]), ["合计", ...values(result.usage)]]));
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
    $("records").replaceChildren(`${arms().length === 2 ? "两边都" : ""}由 ${config.model} 回答，温度 ${config.temperature}，每轮最多写 ${count(config.max_tokens)} Token。`,
      words.rawDownload("下载原始记录", `${name}-原始记录.json`, async () => item));
  }

  function pcaChart(candidates, chosen, width) {
    const height = 236, left = 44, right = 108, top = 12, bottom = 30;
    const x = i => left + i * (width - left - right) / (candidates.length - 1), y = v => top + (1 - v) * (height - top - bottom);
    const chart = svg("svg", {class: "chart", width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
      "aria-label": `各种维数的表现：${candidates.map(c => `${c.d} 维保留差异 ${pct(c.variance)}，相近的人找回 ${pct(c.retention)}`).join("；")}`});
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
      svg("text", {class: "label", x: end, y: y(last.variance) + 3}, "保留的差异"), svg("text", {class: "label strong", x: end, y: Math.max(y(last.retention) + 8, y(last.variance) + 22)}, "找回相近的人"));
    candidates.forEach((c, i) => {
      chart.append(svg("text", {class: c.d === chosen ? "strong" : "", x: x(i), y: height - 8, "text-anchor": "middle"}, c.d));
      chart.append(hint(svg("rect", {class: "hit", x: x(i) - slot / 2, y: 0, width: slot, height}), `${c.d} 维${c.d === chosen ? "，选中" : ""}\n找回相近的人 ${pct(c.retention)}\n保留的差异 ${pct(c.variance)}\n还原误差 ${fixed(c.rmse, 4)}`));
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
    heading.append(el("h3", `${genre(name)}：${r.reason ? "没有算成" : pca ? `压到 ${r.d} 维` : `分成 ${r.k} 群`}`),
      el("p", `用 ${count(r.fit)} 人学习，${count(r.validation)} 人挑方案，${count(r.test)} 人检验`, "note"));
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
        left.append(el("h4", "为什么是这个维数"), el("p", "两条线都过 80% 的最小维数胜出。", "note"), pcaChart(candidates, r.d, width),
          detail("看具体数值", table(["维数", "保留的差异", "找回相近的人", "还原误差"], candidates.map(c => [c.d, pct(c.variance), pct(c.retention), fixed(c.rmse, 4)]))));
        const result = el("p", undefined, "big");
        result.append(el("strong", pct(r.test_retention), "figure"), el("span", "的相近用户还找得回来"), badge(r.status, r.status === "通过"));
        right.append(el("h4", "换一批人检验"), result, el("h4", `抽查 ${r.sampled} 人`), el("p", "每格是一个人，数字是 10 个相近的人里找回几个。", "note"), cells,
          el("p", `少于 8 个的有 ${r.fallback} 人（红色），最少的一位只找回 ${r.worst_kept} 个。`));
      } else {
        left.append(el("h4", "为什么是这个群数"), el("p", "轮廓系数最高的分法胜出，越高说明分得越开。", "note"), kmeansChart(candidates, r.k, width));
        const list = el("ul", undefined, "clusters");
        for (const c of clusters) {
          const item = el("li"), bar = el("i");
          bar.style.width = `${100 * c.share}%`;
          item.append(el("strong", `第 ${c.cluster + 1} 群`), el("span", `${count(c.count)} 人`), bar, el("p", `爱看${Object.keys(c.top3).map(genre).join("、")}`, "note"));
          list.append(item);
        }
        left.append(el("h4", "每群有多少人，爱看什么"), list);
        right.append(el("h4", `抽查 ${r.sampled} 人`), el("p", "每格是一个人的轮廓系数，负数表示站在两群的边界上，不一定分错。", "note"), cells,
          el("p", r.check ? `有 ${r.check} 人是负数（红色）。` : "没有人是负数。"));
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
      $("verdict").append(badge(matched === list.length ? "两种做法算出的结果完全一致" : `有 ${list.length - matched} 类的结果不一致`, matched === list.length));
    }
    const accurate = arms().filter(a => !a.result.answer_errors.length).length;
    $("verdict").append(badge(accurate === arms().length ? "模型写的结论全部核对无误" : `有 ${arms().length - accurate} 份结论对不上`, accurate === arms().length));
    if (pca) {
      const passed = list.filter(r => r.status === "通过").length;
      $("verdict").append(badge(`${list.length} 类里有 ${passed} 类达标`, passed === list.length));
    }
    const fields = pca ? ["压到几维", "省了多少", "找回相近的人", "还原误差", "找回太少的人", "结论"] : ["分成几群", "挑选时轮廓系数", "检验时轮廓系数", "到群中心的距离", "站在边界的人", "最低轮廓系数"];
    const body = list.map(r => {
      const values = pca ? [r.d ?? "—", pct(r.compression), pct(r.test_retention), fixed(r.test_rmse, 4), r.reason ? "—" : `${r.fallback} / ${r.sampled}`, badge(r.status, r.status === "通过")]
        : [r.k ?? "—", fixed(r.validation_silhouette, 4), fixed(r.test_silhouette, 4), fixed(r.test_msd, 4), r.reason ? "—" : `${r.check} / ${r.sampled}`, fixed(r.worst_silhouette, 4)];
      const pick = button(genre(r.genre), () => drill(r.genre, true)); pick.dataset.genre = r.genre;
      return [pick, count(r.test), ...values];
    });
    $("table").replaceChildren(table(["电影类型", "检验人数", ...fields], body));
    for (const tr of $("table").querySelectorAll("tbody tr")) tr.onclick = event => { if (event.target.tagName !== "BUTTON") tr.querySelector("button").click(); };
    drill((list.find(r => r.status === "需复核") || list[0]).genre, false);
  }
  function show(id, item = archive[id]) {
    stop();
    task = id;
    current = item;
    const historical = current === archive[id];
    buttons.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.case === id)));
    $("all").hidden = !historical;
    $("source").textContent = historical ? "历史记录" : "刚跑的，已完成";
    $("notice").textContent = historical ? "这是第 35 组的正式实验记录，看它不会调用模型。" : "";
    $("lab").hidden = false;
    totals();
    timeline();
    step(0);
    records();
    evidence();
    fit();
  }
  function savings(visible) {
    for (const b of buttons) {
      const item = visible && archive[b.dataset.case];
      b.querySelector(".case-saving").textContent = item ? `省 ${(100 * saving(item)).toFixed(0)}%` : "";
    }
  }
  function overview() {
    let base = 0, ptc = 0;
    const max = Math.max(...Object.values(archive).map(item => tokens(item.standard)));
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
    $("overview").replaceChildren(table(["题目", "", el("span", "标准调用", "th-key standard"), el("span", "PTC", "th-key ptc"), "PTC 省了"], values),
      el("p", "数字是总 Token。合计是先加起来再算比例。每种情况只跑了一次。", "note"));
  }
  function download() {
    const keys = [...new Set(rows().flatMap(Object.keys))];
    const lines = [keys, ...rows().map(row => keys.map(k => row[k] ?? ""))];
    const csv = lines.map(line => line.map(v => `"${String(v).replaceAll('"', '""')}"`).join(",")).join("\r\n");
    const a = el("a");
    a.href = URL.createObjectURL(new Blob(["﻿", csv], {type: "text/csv;charset=utf-8"}));
    a.download = `${caseName(task)}-${current === archive[task] ? "历史记录" : "现场结果"}.csv`;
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
