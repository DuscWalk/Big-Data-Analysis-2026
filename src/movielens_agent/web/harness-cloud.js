"use strict";
// Opening the live workspace never submits a model request or loads archived scores.
window.harnessCloud = ({buttons, show, stop, loadArchive, savings}) => {
  const key = "movieLens.harness.ticket";
  const run = $("run"), dialog = $("confirm"), job = $("job"), panel = $("progress");
  const titles = {standard: "标准调用", ptc: "PTC", both: "两种做法"};
  const genres = ["Action", "Adventure", "Animation", "Comedy", "Crime", "Drama", "Horror", "Romance", "Sci-Fi", "Thriller"];
  const tasks = {
    "2.1": ["单类降维", "给动作片观众的口味画像选一个合适的维数，再看压缩之后还能不能找到口味相近的人。"],
    "2.2": ["十类降维", "十种电影的观众各做一遍：压缩口味画像，再看还能不能找到口味相近的人。一共算十次。"],
    "3.1": ["单类分群", "把动作片观众分成 2 到 6 群，挑最合适的一种，再看每群爱看什么。"],
    "3.2": ["十类分群", "十种电影的观众各分一遍群，再看每群爱看什么。一共算十次。"],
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
    run.textContent = busy ? "正在跑" : "开始";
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
      ["模型写一段程序", single ? "说清楚要算什么，一次交给服务器" : "用循环把十种电影都写进去，一次交给服务器"],
      [single ? "服务器照着算" : "服务器照着算十次", "完整结果留在服务器上"],
      ["只有摘要回到模型", "模型看完摘要就写结论"],
    ] : [
      [single ? "模型提一次要求" : "模型提十次要求", single ? "直接要这一类的结果" : "每种电影都单独要一次"],
      [single ? "服务器照着算" : "服务器照着算十次", "每次都整理出完整结果"],
      [single ? "完整结果回到模型" : "十份完整结果全回到模型", "模型把明细都读完，再写结论"],
    ];
    const list = node("ol", "", "route");
    for (const [title, text] of path) {
      const item = node("li", "");
      item.append(node("strong", title), node("p", text, "note"));
      list.append(item);
    }
    return list;
  }
  function draw(arm, progress, total) {
    const box = node("article", "", `lane ${arm}`), line = node("div", "", "lane-title");
    line.append(node("h3", titles[arm]), ...(progress || busy ? [node("span", progress?.phase || "在等", "badge")] : []));
    box.append(line);
    if (!progress) { box.append(route(arm, total)); return box; }
    const figures = node("dl", "", "figures");
    for (const [label, value] of [["问了模型几次", progress.request], ["算完了几类", `${progress.evaluate} / ${total}`],
      ["送回模型的字节", progress.bytes], ["已经用掉的 Token", progress.tokens]]) {
      const field = node("div", "");
      field.append(node("dt", label), node("dd", value?.toLocaleString("zh-CN") ?? "—"));
      figures.append(field);
    }
    const cells = node("ol", "", `cells${total === 1 ? " single" : ""}`);
    cells.setAttribute("aria-label", `${titles[arm]}已经算完的类型`);
    for (const genre of genres.slice(0, total)) cells.append(node("li", words.genre(genre), progress.genres.includes(genre) ? "done" : ""));
    box.append(figures, cells);
    if (progress.rejected) box.append(node("p", `有 ${progress.rejected} 次要求不合格被退回，用掉的 Token 也算在内。`, "flag"));
    if (progress.actions.length) {
      const fold = node("details");
      fold.append(node("summary", arm === "ptc" ? "看模型写的程序" : "看模型提的要求"), node("pre", progress.actions.map(a => {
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
    $("notice").textContent = state ? (state.status === "failed" ? "下面是停下之前的进展。" : "Token 只算已经收到的回答，跑完前会一直涨。") : ready ? service : "";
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
      if (generation === version) $("notice").textContent = "历史记录没读出来，仍然可以现场跑。";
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
      message("连接断了。先查一下这次跑到哪了，别重新提交，免得重复收费。", "查一下", () => poll(ticket));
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
      message(`「${tasks[status.case][0]}」正在云端跑。`, history ? "看进度" : null, history ? openLive : null);
      displayLive();
      setTimeout(() => poll(ticket), 1500);
      return;
    }
    finish();
    if (status.status === "completed") {
      results.set(`${status.case}:${status.mode}`, status.data);
      currentRun = null;
      message(`「${tasks[status.case][0]}」跑完了。`, "看结果", () => {
        $("mode").value = status.mode;
        select(status.case, false);
      });
    } else message(`「${tasks[status.case][0]}」没有跑完，已经停下，不会自动重试。`);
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
    $("target").textContent = `${tasks[task][0]}，${$("mode").value === "both" ? "两种做法各跑一遍" : "只跑" + ($("mode").value === "ptc" ? " PTC" : "标准调用")}，由 gpt-5.6-sol 回答。`;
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
      message("不确定有没有提交成功，先查一下。", "查一下", () => poll(ticket));
      return;
    }
    poll(ticket);
  };
  async function connect() {
    let capabilities;
    try { capabilities = await api(); } catch {
      service = "连不上服务器，看看它开机了没有。";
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
    service = needsKey ? "现场跑要用 gpt-5.6-sol。先在模型设置里填好 www.aidjapi.top 的密钥，再回来点“开始”。" :
      capabilities.missing ? "服务器上还没放好用户画像，暂时不能现场跑。历史记录照常可看。" : !window.isSecureContext ?
      "现场跑需要安全连接，请用 https 开头的网址打开。" : "已经连上服务器，选一道题就能开始。";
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
