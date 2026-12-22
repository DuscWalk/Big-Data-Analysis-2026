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
    "3.1": ["单类分群", "把动作片观众分成 2 到 6 群，取轮廓系数最高的分法。"],
    "3.2": ["十类分群", "10 种电影类型各分一次群，群数从 2 到 6 中取轮廓系数最高的。"],
  };
  let task = "2.2", liveTask = task, history = false, ready = false, busy = false, currentRun = null;
  let service = "正在连接服务器…", generation = 0, needsKey = false;
  const results = new Map();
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
  function offline() { if (!ready && !busy && !history) needsKey ? message(service, "去模型设置", () => { location.href = "/?settings=models"; }) : message(service, "重新连接", connect); }
  function controls() {
    run.disabled = !ready || busy;
    run.textContent = busy ? "运行中" : "开始";
    savings(history);
    $("mode").disabled = busy;
    buttons.forEach(b => {
      b.disabled = busy && !history;
      b.setAttribute("aria-pressed", String(b.dataset.case === task));
    });
    $("live-tab").setAttribute("aria-pressed", String(!history));
    $("history-tab").setAttribute("aria-pressed", String(history));
    document.body.dataset.kind = task.startsWith("2.") ? "reduce" : "cluster";
    $("launcher").hidden = history;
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
    if (history) return;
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
  async function select(id, archived) {
    const version = ++generation;
    stop();
    history = archived;
    task = id;
    controls();
    panel.hidden = true;
    $("lab").hidden = true;
    if (!history) { liveTask = task; displayLive(); offline(); return; }
    if (!ready && !busy) job.hidden = true;
    $("notice").textContent = "正在读取历史记录…";
    try {
      await loadArchive();
      if (generation === version) show(id);
    } catch {
      if (generation === version) $("notice").textContent = "历史记录读取失败，仍可现场运行。";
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
    if (!history) {
      task = status.case;
      $("mode").value = status.mode;
    }
    currentRun = status;
    if (status.status === "running") {
      controls();
      message(`「${tasks[status.case][0]}」正在运行。`, history ? "查看进度" : null, history ? openLive : null);
      displayLive();
      setTimeout(() => poll(ticket), 1500);
      return;
    }
    finish();
    if (status.status === "completed") {
      results.set(`${status.case}:${status.mode}`, status.data);
      currentRun = null;
      message(`「${tasks[status.case][0]}」已完成。`, "查看结果", () => {
        $("mode").value = status.mode;
        select(status.case, false);
      });
    } else message(`「${tasks[status.case][0]}」未完成，已停止，不会自动重试。`);
    displayLive();
  }
  function openLive() {
    if (currentRun) $("mode").value = currentRun.mode;
    select(currentRun?.case ?? liveTask, false);
  }
  buttons.forEach(b => { b.onclick = () => select(b.dataset.case, history); });
  $("live-tab").onclick = openLive;
  $("history-tab").onclick = () => select(task, true);
  $("mode").onchange = () => select(task, false);
  run.onclick = () => {
    $("target").textContent = `${tasks[task][0]}，${$("mode").value === "both" ? "标准调用和 PTC 各运行一次" : "只运行" + ($("mode").value === "ptc" ? " PTC" : "标准调用")}，模型 DeepSeek-V4.1-Flash Max（deepseek-flash）。`;
    dialog.showModal();
  };
  $("cancel").onclick = () => dialog.close();
  dialog.onclose = () => { $("code").value = ""; };
  $("form").onsubmit = async event => {
    event.preventDefault();
    if (run.disabled || history) return;
    const ticket = Array.from(crypto.getRandomValues(new Uint8Array(32)), x => x.toString(16).padStart(2, "0")).join("");
    const mode = $("mode").value;
    const body = JSON.stringify({case: task, mode, ticket, code: $("code").value, confirmed: true});
    dialog.close();
    sessionStorage.setItem(key, ticket);
    busy = true;
    currentRun = {case: task, mode, counts: {}, status: "running"};
    select(task, false);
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
      capabilities.missing ? "服务器上没有用户画像，不能现场运行。历史记录可以查看。" : !window.isSecureContext ?
      "现场运行需要安全连接，请改用 https 开头的网址。" : "";
    const ticket = sessionStorage.getItem(key);
    busy = Boolean(ticket);
    controls();
    displayLive();
    if (ticket) poll(ticket);
    else offline();
  }
  select(task, false);
  connect();
};
