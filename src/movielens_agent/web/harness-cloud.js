"use strict";
// Opening the live workspace never submits a model request or loads archived scores.
window.harnessCloud = ({buttons, show, stop, loadArchive, savings}) => {
  const key = "movieLens.harness.ticket";
  const run = $("run"), dialog = $("confirm"), job = $("job"), panel = $("progress");
  const titles = {standard: "标准调用", ptc: "PTC", both: "两种做法"};
  const genres = ["Action", "Adventure", "Animation", "Comedy", "Crime", "Drama", "Horror", "Romance", "Sci-Fi", "Thriller"];
  const tasks = {
    "2.1": ["单类降维", "为动作片观众的画像选维数，再检查压缩后相近的用户是否还相近。"],
    "2.2": ["十类降维", "10 种电影类型各算一次：为观众画像选维数，再检查压缩后相近的用户是否还相近。"],
    "3.1": ["单类聚类", "对动作片观众执行 K-Means 聚类（K = 2 到 6），取验证轮廓系数最高的簇数。"],
    "3.2": ["十类聚类", "对 10 种电影类型各执行一次 K-Means 聚类，簇数从 2 到 6 中取轮廓系数最高的。"],
  };
  let task = "2.2", liveTask = task, view = "live", ready = false, busy = false, currentRun = null;
  let service = "正在连接服务器…", generation = 0, needsKey = false, activeRecentId = null, recentItems = [];
  const results = new Map(), recentCache = new Map();
  const formatTime = iso => {
    try { return new Date(iso).toLocaleString("zh-CN", {month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false}); }
    catch { return iso || ""; }
  };
  async function api(path = "", options = {}) {
    const response = await fetch(`/api/v1/harness${path}`, options);
    const body = await response.json();
    if (!response.ok) throw Object.assign(new Error(body.detail), {status: response.status});
    return body;
  }
  function message(text, label, callback) {
    job.hidden = false;
    job.textContent = text;
    if (callback) {
      const button = node("button", label);
      button.onclick = callback;
      job.append(button);
    }
  }
  function offline() { if (!ready && !busy && view === "live") needsKey ? message(service, "去模型设置", () => { location.href = "/?settings=models"; }) : message(service, "重新连接", connect); }
  function controls() {
    const archiveMode = view === "archive", liveMode = view === "live", recentMode = view === "recent";
    run.disabled = !ready || busy;
    run.textContent = busy ? "运行中" : "开始";
    savings(archiveMode);
    $("mode").disabled = busy;
    buttons.forEach(b => {
      b.disabled = busy && liveMode;
      b.setAttribute("aria-pressed", String(b.dataset.case === task));
    });
    $("live-tab").setAttribute("aria-pressed", String(liveMode));
    $("recent-tab").setAttribute("aria-pressed", String(recentMode));
    $("history-tab").setAttribute("aria-pressed", String(archiveMode));
    document.body.dataset.kind = task.startsWith("2.") ? "reduce" : "cluster";
    $("launcher").hidden = !liveMode;
    $("recent").hidden = !recentMode;
    $("experiment").textContent = tasks[task][0];
    $("description").textContent = tasks[task][1];
  }
  // Before a run: how the result travels back. During a run: recorded events only.
  function route(arm, total) {
    const single = total === 1;
    const path = arm === "ptc" ? [
      ["模型写一段程序", single ? "" : "循环处理 10 种类型"],
      [single ? "服务器计算 1 次" : "服务器计算 10 次", "完整结果留在服务器"],
      ["摘要发回模型"],
    ] : [
      [single ? "模型调用 1 次" : "模型调用 10 次", single ? "" : "每种类型 1 次"],
      [single ? "服务器计算 1 次" : "服务器计算 10 次"],
      [single ? "完整结果发回模型" : "10 份完整结果发回模型"],
    ];
    const list = node("ol", "", "route");
    for (const [title, text] of path) {
      const item = node("li", "");
      item.append(node("strong", title), ...(text ? [node("p", text, "note")] : []));
      list.append(item);
    }
    return list;
  }
  function draw(arm, progress, total) {
    const box = node("article", "", `lane ${arm}`), line = node("div", "", "lane-title");
    line.append(node("h3", titles[arm]), ...(progress || busy ? [node("span", progress?.phase || "等待中", "badge")] : []));
    box.append(line);
    if (!progress) { box.append(route(arm, total)); return box; }
    const figures = node("dl", "", "figures");
    for (const [label, value] of [["模型请求", progress.request], ["已算类型", `${progress.evaluate} / ${total}`],
      ["发回模型的字节", progress.bytes], ["已用 Token", progress.tokens]]) {
      const field = node("div", "");
      field.append(node("dt", label), node("dd", value?.toLocaleString("zh-CN") ?? "—"));
      figures.append(field);
    }
    const cells = node("ol", "", `cells${total === 1 ? " single" : ""}`);
    cells.setAttribute("aria-label", `${titles[arm]}已算类型`);
    for (const genre of genres.slice(0, total)) cells.append(node("li", words.genre(genre), progress.genres.includes(genre) ? "done" : ""));
    box.append(figures, cells);
    if (progress.rejected) box.append(node("p", `${progress.rejected} 次调用因参数有误被退回，Token 已计入。`, "flag"));
    if (progress.actions.length) {
      const fold = node("details");
      fold.append(node("summary", arm === "ptc" ? "查看模型写的程序" : "查看模型的调用参数"), node("pre", progress.actions.map(a => {
      if (a.name === "run_typescript") {
        try { return JSON.parse(a.arguments).source ?? a.arguments; } catch { return a.arguments; }
      }
      return `${a.name}(${a.arguments})`;
    }).join("\n")));
      box.append(fold);
    }
    return box;
  }
  function displayLive() {
    if (view !== "live") return;
    const mode = $("mode").value;
    const state = currentRun?.case === task && currentRun.mode === mode ? currentRun : null;
    const result = results.get(`${task}:${mode}`);
    if (result && !state && !busy) {
      panel.hidden = true;
      show(task, result);
      return;
    }
    $("lab").hidden = true;
    $("notice").textContent = state ? (state.status === "failed" ? "以下是停止前的进度。" : "Token 按已收到的回答累计。") : ready ? service : "";
    const modes = mode === "both" ? ["standard", "ptc"] : [mode];
    panel.replaceChildren(...modes.map(arm => draw(arm, state?.counts[arm], task.endsWith(".2") ? 10 : 1)));
    panel.hidden = false;
  }
  async function openRecentItem(item, version) {
    activeRecentId = item.id;
    renderRecentList();
    $("notice").textContent = "正在读取该次运行详情…";
    try {
      let detail = recentCache.get(item.id);
      if (!detail) {
        detail = await api(`/runs/${encodeURIComponent(item.id)}`);
        recentCache.set(item.id, detail);
      }
      if (generation !== version || view !== "recent") return;
      task = detail.case;
      controls();
      show(detail.case, detail.data, `最近运行 · ${formatTime(detail.finished_at)}`);
    } catch {
      if (generation === version) $("notice").textContent = "读取该次运行详情失败。";
    }
  }
  function renderRecentList() {
    const box = $("recent");
    if (!recentItems.length) {
      box.replaceChildren(node("p", "还没有已完成的现场运行记录。切到「现场运行」点「开始」即可产生并持久保留记录。", "note"));
      return;
    }
    const list = node("div", "", "recent-list");
    for (const item of recentItems) {
      const btn = node("button", "", "recent-row");
      btn.type = "button";
      btn.setAttribute("aria-pressed", String(item.id === activeRecentId));
      const head = node("div", "");
      const modelTag = item.model ? `${item.model}${item.reasoning_effort ? " / " + item.reasoning_effort : ""}` : "未知模型";
      head.append(node("strong", `${tasks[item.case]?.[0] || item.case}（${item.case}）`),
        node("span", `${formatTime(item.finished_at)} · ${modelTag}`, "meta"));
      const modeBadge = node("span", titles[item.mode] || item.mode, "badge");
      const tokParts = [];
      if (item.standard_tokens != null) tokParts.push(`标准 ${item.standard_tokens.toLocaleString("zh-CN")}`);
      if (item.ptc_tokens != null) tokParts.push(`PTC ${item.ptc_tokens.toLocaleString("zh-CN")}`);
      const tokEl = node("span", tokParts.join(" · "), "toks");
      let saveEl;
      if (item.saving != null) {
        const s = 100 * item.saving;
        saveEl = node("span", s >= 0 ? `省 ${s.toFixed(2)}%` : `多用 ${(-s).toFixed(2)}%`, s >= 0 ? "saving" : "flag");
      } else {
        saveEl = node("span", "单模式", "meta");
      }
      btn.append(head, modeBadge, tokEl, saveEl);
      btn.onclick = () => {
        const v = ++generation;
        openRecentItem(item, v);
      };
      list.append(btn);
    }
    box.replaceChildren(list);
  }
  async function select(id, nextView) {
    const version = ++generation;
    stop();
    view = nextView;
    task = id;
    controls();
    panel.hidden = true;
    $("lab").hidden = true;
    if (view === "live") { liveTask = task; displayLive(); offline(); return; }
    if (!ready && !busy) job.hidden = true;
    if (view === "recent") {
      $("notice").textContent = "正在读取服务器上的最近运行记录…";
      try {
        const resp = await api("/runs");
        if (generation !== version) return;
        recentItems = resp.items || [];
        const picked = recentItems.find(x => x.id === activeRecentId) || recentItems.find(x => x.case === id) || recentItems[0] || null;
        activeRecentId = picked ? picked.id : null;
        renderRecentList();
        if (picked) await openRecentItem(picked, version);
        else $("notice").textContent = "";
      } catch {
        if (generation === version) $("notice").textContent = "读取最近运行记录失败，请确认服务器已开机。";
      }
      return;
    }
    $("notice").textContent = "正在读取报告基准…";
    try {
      await loadArchive();
      if (generation === version) {
        savings(true);
        show(id);
      }
    } catch {
      if (generation === version) $("notice").textContent = "报告基准读取失败，仍可现场运行。";
    }
  }
  function finish() {
    sessionStorage.removeItem(key);
    busy = false;
    controls();
  }
  async function poll(ticket) {
    let status;
    try {
      status = await api("/runs/current", {headers: {"X-Harness-Ticket": ticket}});
    } catch (error) {
      if (error.status === 404) { finish(); message(error.message); displayLive(); return; }
      message("连接中断。请先查询进度，重新提交会重复计费。", "查询进度", () => poll(ticket));
      return;
    }
    liveTask = status.case;
    if (view === "live") {
      task = status.case;
      $("mode").value = status.mode;
    }
    currentRun = status;
    if (status.status === "running") {
      controls();
      message(`「${tasks[status.case][0]}」正在运行。`, view !== "live" ? "查看进度" : null, view !== "live" ? openLive : null);
      displayLive();
      setTimeout(() => poll(ticket), 1500);
      return;
    }
    finish();
    if (status.status === "completed") {
      results.set(`${status.case}:${status.mode}`, status.data);
      currentRun = null;
      message(`「${tasks[status.case][0]}」已完成，已自动保存到「最近运行」。`, "查看结果", () => {
        $("mode").value = status.mode;
        select(status.case, "live");
      });
    } else message(`「${tasks[status.case][0]}」未完成，已停止，不会自动重试。`);
    displayLive();
  }
  function openLive() {
    if (currentRun) $("mode").value = currentRun.mode;
    select(currentRun?.case ?? liveTask, "live");
  }
  buttons.forEach(b => {
    b.onclick = () => {
      if (view === "recent") {
        const hit = recentItems.find(x => x.case === b.dataset.case);
        if (hit) {
          const v = ++generation;
          openRecentItem(hit, v);
        } else {
          task = b.dataset.case;
          controls();
          $("notice").textContent = `「${tasks[task][0]}」暂无现场运行记录，可切到「现场运行」执行或看「报告基准」。`;
        }
        return;
      }
      select(b.dataset.case, view);
    };
  });
  $("live-tab").onclick = openLive;
  $("recent-tab").onclick = () => select(task, "recent");
  $("history-tab").onclick = () => select(task, "archive");
  $("mode").onchange = () => select(task, "live");
  run.onclick = () => {
    $("target").textContent = `${tasks[task][0]}，${$("mode").value === "both" ? "标准调用和 PTC 各运行一次" : "只运行" + ($("mode").value === "ptc" ? " PTC" : "标准调用")}，模型 DeepSeek-V4.1-Flash Max（deepseek-flash）。`;
    dialog.showModal();
  };
  $("cancel").onclick = () => dialog.close();
  dialog.onclose = () => { $("code").value = ""; };
  $("form").onsubmit = async event => {
    event.preventDefault();
    if (run.disabled || view !== "live") return;
    const ticket = Array.from(crypto.getRandomValues(new Uint8Array(32)), x => x.toString(16).padStart(2, "0")).join("");
    const mode = $("mode").value;
    const body = JSON.stringify({case: task, mode, ticket, code: $("code").value, confirmed: true});
    dialog.close();
    sessionStorage.setItem(key, ticket);
    busy = true;
    currentRun = {case: task, mode, counts: {}, status: "running"};
    select(task, "live");
    message("正在提交…");
    try {
      await api("/runs", {method: "POST", headers: {"Content-Type": "application/json"}, body});
    } catch (error) {
      if (error.status && error.status < 500) {
        finish(); currentRun = null; message(error.message); displayLive(); return;
      }
      message("无法确认是否已提交。请先查询进度，重新提交可能重复计费。", "查询进度", () => poll(ticket));
      return;
    }
    poll(ticket);
  };
  async function connect() {
    let capabilities;
    try { capabilities = await api(); } catch {
      service = "连不上服务器，请确认服务器已开机。";
      displayLive();
      offline();
      return;
    }
    job.hidden = true;
    if (capabilities.pdf) {
      $("pdf").href = "/api/v1/harness/report.pdf";
      $("pdf").hidden = false;
    }
    ready = capabilities.live && window.isSecureContext;
    needsKey = capabilities.missing === "key";
    $("code-field").hidden = !capabilities.code; $("code").required = capabilities.code;
    service = needsKey ? "现场运行使用 DeepSeek-V4.1-Flash Max，请先在模型设置里填写 api.deepseek.com 的密钥。" :
      capabilities.missing ? "服务器上没有用户画像，不能现场运行。报告基准可以查看。" : !window.isSecureContext ?
      "现场运行需要安全连接，请改用 https 开头的网址。" : "";
    const ticket = sessionStorage.getItem(key);
    busy = Boolean(ticket);
    controls();
    displayLive();
    if (ticket) poll(ticket);
    else offline();
  }
  select(task, "live");
  connect();
};
