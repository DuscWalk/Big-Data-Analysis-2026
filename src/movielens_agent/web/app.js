"use strict";
const state = { session: null, task: null, detail: null, qualityTask: null, sending: false, timer: null, messageTimer: null, epoch: 0, navigation: 0, messageLoad: 0, configurationRef: null, configurationSelection: 0, explained: new Set(), inflight: new Set(), drafts: new Map(), empty: true, dismissed: null };
const statuses = { queued: "排队中", running: "进行中", succeeded: "已完成", failed: "没有完成", unknown: "等待核实" };
const kinds = { clean: "清洗结果", predict: "预测结果", cluster: "分群结果", reduce: "降维结果" };
const labels = words.tables, dimensions = words.dimensions;
const number = value => Number.isFinite(value) ? value.toLocaleString("zh-CN") : "—";
const score = value => Number.isFinite(value) ? String(Number(value.toFixed(2))) : "无法评价";
const utc = value => new Date(value * 1000).toISOString().slice(0, 16).replace("T", " ");
const clock = value => new Date(value).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
const narrow = matchMedia("(max-width: 900px)");
function duration(from, to) {
  const seconds = Math.round((new Date(to) - new Date(from)) / 1000);
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  return seconds < 60 ? seconds + " 秒" : Math.floor(seconds / 60) + " 分" + (seconds % 60 ? " " + seconds % 60 + " 秒" : "钟");
}
function art(kind) {
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), use = document.createElementNS(ns, "use");
  svg.setAttribute("viewBox", "0 0 240 240"); svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "/static/posters.svg#" + kind); svg.append(use); return svg;
}
function notice(text) { $("notice").textContent = text ? words.plain(text) : ""; $("notice").classList.toggle("hidden", !text); }
async function api(path, options = {}) {
  const response = await fetch("/api/v1" + path, { ...options, headers: { "Content-Type": "application/json", ...options.headers } });
  const body = await response.json();
  if (!response.ok) { const error = new Error(body.content || (typeof body.detail === "string" ? body.detail : body.detail?.message) || "请求未完成"); error.status = response.status; error.body = body; throw error; }
  return body;
}
const route = () => "/sessions/" + encodeURIComponent(state.session);
function artifactRoute(ref) { return route() + "/artifacts/" + encodeURIComponent(ref.artifact_id) + "/versions/" + encodeURIComponent(ref.version); }
// The result panel opens beside the conversation when a task has something to show, and stays closed once dismissed.
function showResult(open, byReader = false) {
  if (byReader) state.dismissed = open ? null : state.task;
  document.body.classList.toggle("has-result", open);
  $("results").classList.toggle("hidden", !open);
  $("open-result").classList.toggle("hidden", open || !state.task);
}
function resultKind(kind, title = kinds[kind]) {
  $("results").dataset.kind = $("open-result").dataset.kind = kind;
  $("result-title").textContent = title;
  $("open-result").querySelector("span").textContent = "查看" + title;
  for (const use of [$("result-art"), $("open-result")].map(element => element.querySelector("use"))) use.setAttribute("href", "/static/posters.svg#" + kind);
}
function taskStatus(status, text = "") {
  $("task-status").replaceChildren(node("span", statuses[status] || status, "status " + status), ...(text ? [node("span", text)] : []));
}
function resetResult(clearTask = false) {
  $("analysis-task-summary").classList.add("hidden");
  state.qualityTask = null; state.detail = null;
  if (!state.task || clearTask) {
    taskStatus(state.task ? "正在读取…" : "等待请求");
    $("task-error").classList.add("hidden"); $("attempts-panel").classList.add("hidden"); $("attempts").replaceChildren();
    $("task-configuration-panel").classList.add("hidden"); $("task-configuration").replaceChildren(); $("method").replaceChildren();
  }
  $("quality").classList.add("hidden");
  if (!state.task) showResult(false);
}
function startScreen() {
  document.body.classList.toggle("is-start", state.empty && !state.task && !state.inflight.has(state.session));
}
async function openSession(session) {
  sending(true, "正在打开对话…");
  const navigation = ++state.navigation;
  const value = await api("/sessions/" + encodeURIComponent(session));
  if (navigation !== state.navigation) return;
  const firstLoad = !state.session;
  if (state.session) state.drafts.set(state.session, $("prompt").value);
  clearTimeout(state.timer); clearTimeout(state.messageTimer);
  state.epoch++; state.session = session; state.task = value.active_task_id; state.explained.clear(); resetResult(true);
  state.configurationRef = null; state.configurationSelection++;
  try {
    const ref = JSON.parse(localStorage.getItem("movielens-governance-" + session));
    if (ref?.artifact_id === "governance.configuration" && typeof ref.version === "string") state.configurationRef = ref;
  } catch {}
  document.dispatchEvent(new Event("movielens-session"));
  await window.analysisWorkbench?.openSession(session);
  $("task-select").replaceChildren(new Option("正在读取…", ""));
  // Keep what the user already typed while the first session was still loading.
  $("prompt").value = state.drafts.get(session) || (firstLoad ? $("prompt").value : "");
  if (!$("prompt").value) window.analysisWorkbench?.example();
  sending(true, "正在打开对话…"); notice("");
  localStorage.setItem("movielens-session", session);
  const url = new URL(location.href);
  url.searchParams.set("session", session);
  history.replaceState(null, "", url.pathname + url.search + url.hash);
  $("session-caption").textContent = "会话 已就绪";
  try {
    await loadMessages();
    if (navigation !== state.navigation) return;
    await refreshTasks(false);
    loadRecent();
  } catch (error) {
    if (navigation === state.navigation) sending(state.inflight.has(session));
    throw error;
  }
}
async function newSession() {
  sending(true, "正在准备新对话…");
  try {
    const session = await api("/sessions", { method: "POST", body: JSON.stringify({ title: "MovieLens 实验" }) });
    notice(""); await openSession(session.session_id);
  } catch (error) { sending(false); throw error; }
}
async function renderMessage(item, session) {
  const meta = item.metadata || {}, mine = item.role === "user";
  const container = node("article", undefined, "message " + item.role + (item.status === "failed" ? " failed" : ""));
  container.dataset.messageId = item.message_id;
  container.append(node("h3", mine ? "你" : "助手", "sr-only"));
  const body = node("div", undefined, "body");
  if (mine) {
    body.textContent = item.content.trim();
    if (body.textContent.length > 280) {
      body.classList.add("clamped");
      const more = node("button", "展开", "text-button"); more.type = "button";
      more.addEventListener("click", () => { more.textContent = body.classList.toggle("clamped") ? "展开" : "收起"; });
      container.append(body, more);
    } else container.append(body);
    return container;
  }
  const receipt = meta.response_origin === "application_receipt";
  body.append(words.markdown(meta.analysis_selection && receipt ? "开始分析了。算完后我会接着回答这个问题。" : words.plain(item.content)));
  container.append(body);
  if (meta.analysis_selection) await window.analysisWorkbench?.decorate(container, item, session);
  else if (receipt && meta.task_ids?.length) container.append(resultCard("clean", meta.task_ids.at(-1)));
  if (meta.configuration_change) container.append(node("p", "已保存清洗方案“" + meta.configuration_change.name + "”" + (meta.configuration_change.default_changed ? "，并设为默认" : ""), "note"));
  const reportAnswer = item.task_id && meta.validation?.policy?.startsWith("quality-facts-");
  const retryCodes = ["MODEL_HTTP_ERROR", "MODEL_TIMEOUT", "MODEL_CONNECTION_ERROR", "MODEL_NOT_CONFIGURED", "MODEL_TRUNCATED", "MODEL_INVALID_RESPONSE", "EXPLANATION_PLAN_INVALID"];
  const actions = node("div", undefined, "message-actions");
  if (reportAnswer && item.status === "failed") {
    if (meta.retryable || retryCodes.includes(meta.error?.code)) {
      const retry = node("button", "重新回答", "secondary retry-explanation"); retry.type = "button";
      retry.disabled = state.sending;
      retry.addEventListener("click", () => retryExplanation(item).catch(error => notice(error.message)));
      actions.append(retry);
    }
    const report = node("button", "先看清洗结果", "secondary report-view"); report.type = "button";
    report.addEventListener("click", () => openTask(item.task_id).catch(error => notice(error.message)));
    actions.append(report);
  }
  if (meta.request_id?.startsWith("explain:")) state.explained.add(meta.request_id.slice(8));
  if (meta.tool_calls?.length || meta.model_calls?.length) callRecord(container, actions, item, session);
  if (actions.children.length) container.insertBefore(actions, container.querySelector(".trace-view"));
  return container;
}
// What the assistant looked up, in words. The untouched records are a download.
function callRecord(container, actions, item, session) {
  const meta = item.metadata, count = meta.tool_calls?.length || 0;
  const button = node("button", count ? "查了 " + count + " 次数据" : "怎么得出的", "text-button trace"), view = node("div", undefined, "trace-view hidden");
  button.type = "button"; view.id = "call-" + item.message_id;
  button.setAttribute("aria-controls", view.id); button.setAttribute("aria-expanded", "false");
  const load = () => api("/sessions/" + encodeURIComponent(session) + "/messages/" + encodeURIComponent(item.message_id) + "/calls").then(result => ({
    validation: meta.validation, tools: result.items.map(call => ({ ...call, requested_by: call.request_key?.startsWith("evidence:") ? "application" : "model" })), models: result.models }));
  button.addEventListener("click", async () => {
    const open = view.classList.toggle("hidden") === false;
    button.setAttribute("aria-expanded", String(open));
    if (!open || view.children.length) return;
    view.replaceChildren(node("p", "正在读取…", "note"));
    try {
      const record = await load(), steps = node("ol");
      for (const call of record.tools) {
        const good = (call.result?.status || call.status) === "completed";
        const step = node("li", words.tool(call.tool_name)); step.dataset.status = good ? "succeeded" : "failed";
        step.append(node("span", (good ? "" : "没有成功") + (call.requested_by === "application" ? (good ? "" : "，") + "系统自动核对" : ""), "note")); steps.append(step);
      }
      const used = [...new Set((meta.model_calls || []).flatMap(call => call.attempts || []).filter(attempt => attempt.status === "completed").map(attempt => attempt.model + (attempt.provider === "backup" ? "（备用）" : "")))];
      view.replaceChildren(...(steps.children.length ? [steps] : []), ...(used.length ? [node("p", "由 " + used.join("、") + " 回答", "note")] : []), words.rawDownload("下载原始记录", "调用记录.json", load));
    } catch (error) { view.replaceChildren(); view.classList.add("hidden"); button.setAttribute("aria-expanded", "false"); notice(error.message); }
  });
  actions.append(button); container.append(view);
}
function resultCard(kind, taskId) {
  const card = node("button", undefined, "result-card"); card.type = "button"; card.dataset.kind = kind;
  card.append(art(kind), node("strong", kinds[kind]), node("span", "点开查看"));
  card.addEventListener("click", () => openTask(taskId).catch(error => notice(error.message)));
  return card;
}
async function openTask(taskId) {
  if (state.task !== taskId) { state.task = taskId; state.epoch++; resetResult(true); $("task-select").value = taskId; }
  showResult(true, true);
  await loadTask(false);
  $("results").querySelector(".screen-body").scrollTop = 0;
}
async function loadMessages() {
  const session = state.session, generation = ++state.messageLoad, items = [];
  for (let offset = 0; ; offset += 100) {
    const page = await api("/sessions/" + encodeURIComponent(session) + "/messages?offset=" + offset);
    if (session !== state.session || generation !== state.messageLoad) return;
    items.push(...page.items); if (!page.has_more) break;
  }
  const signature = session + JSON.stringify(items.map(item => [item.message_id, item.status, item.content.length, item.metadata?.response_origin]));
  const box = $("messages"), fresh = document.createDocumentFragment(), changed = signature !== state.signature || box.querySelector(".echo");
  const resumed = new Set(items.filter(item => item.metadata?.request_id?.startsWith("analysis-resume:")).map(item => item.request_uid));
  const resolvedAnalysisTasks = new Set(items.filter(item => item.metadata?.analysis_selection && item.metadata.response_origin === "evidence_rendered").flatMap(item => item.metadata.task_ids || []));
  for (const item of items) words.learn(item.content);
  if (changed) for (const item of items) {
    if (item.role === "user" && resumed.has(item.request_uid)) continue;
    if (item.metadata?.analysis_selection && item.metadata.response_origin === "application_receipt" && item.metadata.task_ids?.some(task => resolvedAnalysisTasks.has(task))) continue;
    fresh.append(await renderMessage(item, session));
    if (session !== state.session || generation !== state.messageLoad) return;
  }
  if (changed) box.replaceChildren(fresh);
  state.signature = signature; state.empty = !items.length;
  startScreen();
  window.analysisWorkbench?.acceptMessages(items, session);
  const active = state.inflight.has(session) || items.some(item => item.status === "processing");
  window.analysisWorkbench?.renderFailure();
  sending(active);
  clearTimeout(state.messageTimer);
  if (active) state.messageTimer = setTimeout(() => {
    if (session === state.session) loadMessages().catch(error => { if (session === state.session) notice(error.message); });
  }, 2000);
  if (!changed) return;
  box.scrollTop = box.scrollHeight;
  const latest = box.lastElementChild;
  if (latest) box.scrollTop += latest.getBoundingClientRect().top - box.getBoundingClientRect().top - 24;
}
function sending(active, text = "正在想…") {
  state.sending = active; $("send").disabled = active || !!window.analysisWorkbench?.blocked();
  document.querySelectorAll("#analysis-kind,#analysis-method,#analysis-second,#analysis-compare,#remove-compare,#remove-data,#upload-data,.poster,.data-source").forEach(element => { element.disabled = active; });
  $("send-state").textContent = active ? "" : "Ctrl + Enter 发送";
  document.querySelectorAll("button.retry-explanation").forEach(button => { button.disabled = active; });
  $("request-progress").classList.toggle("hidden", !active);
  $("request-progress-text").textContent = text;
  $("chat-form").setAttribute("aria-busy", String(active));
  $("send").setAttribute("aria-label", active ? "正在回答" : "发送");
}
async function retryExplanation(item) {
  if (state.sending) return;
  const session = state.session;
  state.inflight.add(session);
  const key = "movielens-retry-" + session + ":" + item.message_id;
  let payload;
  try { payload = JSON.parse(localStorage.getItem(key)); } catch {}
  if (!payload?.request_id) payload = { request_id: crypto.randomUUID() };
  localStorage.setItem(key, JSON.stringify(payload));
  sending(true, "正在重新回答…"); notice("");
  try {
    await api("/sessions/" + encodeURIComponent(session) + "/messages/" + encodeURIComponent(item.message_id) + "/retry", {
      method: "POST", body: JSON.stringify(payload)
    });
    localStorage.removeItem(key);
  } catch (error) {
    if (error.body?.request_id === payload.request_id) localStorage.removeItem(key);
    if (session === state.session) notice(error.message);
  } finally {
    state.inflight.delete(session);
    if (session === state.session) {
      sending(false); await loadMessages(); await refreshTasks();
    }
  }
}
// Show the question at once; if the request never lands, the text goes back into the input.
function echo(content) {
  const message = node("article", undefined, "message user echo"); message.append(node("div", content.trim(), "body"));
  $("messages").append(message); $("prompt").value = "";
  startScreen(); $("messages").scrollTop = $("messages").scrollHeight;
}
function restoreDraft(session, content) {
  if (session === state.session) { if (!$("prompt").value) $("prompt").value = content; }
  else if (!state.drafts.get(session)) state.drafts.set(session, content);
}
function clearSubmittedDraft(session, content) {
  if (state.drafts.get(session) === content) state.drafts.delete(session);
  if (state.session === session && $("prompt").value === content) $("prompt").value = "";
}
async function send(content) {
  if (window.analysisWorkbench?.attached()) return window.analysisWorkbench.send(content);
  if (state.sending || !content.trim()) return;
  sending(true); notice("");
  const session = state.session, selectedTask = state.task, configurationRef = state.configurationRef, selection = state.configurationSelection;
  state.inflight.add(session);
  const key = "movielens-pending-" + session;
  let previous = null; try { previous = JSON.parse(localStorage.getItem(key)); } catch {}
  const payload = previous?.content === content && previous?.task_id === selectedTask && JSON.stringify(previous?.configuration_ref || null) === JSON.stringify(configurationRef) ? previous : {
    request_id: crypto.randomUUID(), content, task_id: selectedTask, configuration_ref: configurationRef
  };
  localStorage.setItem(key, JSON.stringify(payload));
  echo(content);
  try {
    const result = await api(route() + "/messages", { method: "POST", body: JSON.stringify(payload) });
    localStorage.removeItem(key); clearSubmittedDraft(session, content);
    window.governanceSettings?.acceptChange(result.configuration_change, session, selection).catch(error => notice(error.message));
  } catch (error) {
    if (error.body?.request_id === payload.request_id) { localStorage.removeItem(key); clearSubmittedDraft(session, content); }
    else restoreDraft(session, content);
    if (error.body?.configuration_change) window.governanceSettings?.acceptChange(error.body.configuration_change, session, selection).catch(() => {});
    if (session === state.session) notice(error.message);
  } finally {
    state.inflight.delete(session);
    if (session === state.session) {
      sending(false);
      await loadMessages(); await refreshTasks();
    }
  }
}
async function refreshTasks(autoExplain = true) {
  const session = state.session;
  if (!session) return;
  clearTimeout(state.timer);
  try {
    const page = await api(route() + "/tasks");
    if (session !== state.session) return;
    const select = $("task-select"); select.replaceChildren();
    if (!page.items.length) select.append(new Option("还没有结果", ""));
    for (const task of page.items) select.append(new Option((task.workflow === "analysis.v2" ? "分析" : "清洗") + " · " + clock(task.created_at), task.task_id));
    const selected = page.items.some(t => t.task_id === state.task) ? state.task : page.items[0]?.task_id || null;
    if (selected !== state.task) { state.task = selected; state.epoch++; resetResult(true); }
    select.value = state.task || "";
    startScreen();
    if (!state.task) document.querySelector(".suggestions").hidden = true;
    else {
      showResult(document.body.classList.contains("has-result") || !narrow.matches && state.dismissed !== state.task);
      await loadTask(autoExplain);
    }
    if (session !== state.session) return;
    if (page.items.some(t => ["queued", "running"].includes(t.status))) state.timer = setTimeout(() => refreshTasks(autoExplain), 2000);
  } catch (error) {
    if (session === state.session) {
      notice(error.message);
      state.timer = setTimeout(() => refreshTasks(autoExplain), 4000);
    }
  }
}
function stageEntries(task) {
  const attempts = task.attempts || [];
  if (task.workflow !== "governance.v1") return attempts;
  const result = Object.keys(words.stages).filter(stage => stage !== "published").flatMap(stage => {
    const existing = attempts.filter(attempt => attempt.stage === stage);
    return existing.length ? existing : [{ stage, status: "pending", external_ids: [] }];
  });
  return result.concat(attempts.filter(attempt => !(attempt.stage in words.stages)));
}
function progressText(metric) {
  const { current, total, unit } = metric;
  if (unit === "percent") return number(current) + "%";
  if (unit === "bytes") {
    const divisor = total >= 1024 * 1024 ? 1024 * 1024 : total >= 1024 ? 1024 : 1;
    const suffix = divisor === 1 ? " B" : divisor === 1024 ? " KiB" : " MiB";
    const format = value => (value / divisor).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
    return format(current) + " / " + format(total) + suffix;
  }
  return number(current) + " / " + number(total) + (unit === "rows" ? " 条" : " 个文件");
}
function renderStages(task) {
  const entries = stageEntries(task), governance = task.workflow === "governance.v1", active = ["queued", "running"].includes(task.status);
  $("attempts-panel").classList.toggle("hidden", !governance || !entries.length);
  if (!governance) return;
  $("attempts-panel").classList.toggle("done", task.status === "succeeded");
  if ($("attempts-panel").dataset.state !== task.task_id + task.status) { $("attempts-panel").dataset.state = task.task_id + task.status; $("attempts-panel").open = task.status !== "succeeded"; }
  const at = entries.findIndex(entry => ["running", "failed", "unknown"].includes(entry.status)), done = entries.filter(entry => entry.status === "succeeded").length;
  const position = "第 " + ((at < 0 ? Math.min(done, entries.length - 1) : at) + 1) + " 步，共 " + entries.length + " 步";
  $("attempts-summary").textContent = task.status === "succeeded" ? "清洗分了 " + entries.length + " 步，看看每步用了多久" : task.status === "queued" ? "在排队，马上开始" : active ? "正在清洗，" + position : "停在" + position;
  $("attempts").replaceChildren(...entries.map(entry => {
    const item = node("li"); item.dataset.status = entry.status;
    item.append(node("strong", words.stages[entry.stage] || "其他处理"));
    const text = entry.status === "succeeded" ? duration(entry.started_at, entry.ended_at) : entry.status === "pending" ? (active ? "" : "没有执行") : statuses[entry.status];
    if (text) item.append(node("span", text));
    if (entry.status !== "running") return item;
    const metrics = entry.progress?.metrics?.length ? entry.progress.metrics : [{ label: "还没有可计量的进度", waiting: true }];
    for (const metric of metrics) {
      const row = node("div", undefined, "meter"), bar = node("progress"), value = metric.waiting ? "" : progressText(metric);
      bar.setAttribute("aria-label", words.plain(metric.label));
      if (!metric.waiting) { bar.max = Math.max(1, metric.total); bar.value = metric.total === 0 ? 1 : metric.current; }
      row.append(node("span", words.plain(metric.label)), node("span", value), bar); item.append(row);
    }
    return item;
  }));
}
async function loadTask(autoExplain = true) {
  const epoch = state.epoch, taskId = state.task;
  const task = await api(route() + "/tasks/" + taskId);
  if (epoch !== state.epoch || taskId !== state.task) return;
  state.detail = task;
  $("task-error").textContent = words.plain(task.error || ""); $("task-error").classList.toggle("hidden", !task.error || task.workflow === "analysis.v2");
  $("task-configuration-panel").classList.toggle("hidden", !task.configuration || task.workflow === "analysis.v2");
  if (task.configuration) renderConfiguration(task);
  renderStages(task);
  document.querySelector(".suggestions").hidden = task.workflow === "analysis.v2";
  if (task.workflow === "analysis.v2") {
    resetResult(); state.detail = task;
    $("analysis-task-summary").classList.remove("hidden");
    await window.analysisWorkbench?.renderTask(task, epoch);
    return;
  }
  resultKind("clean", ["queued", "running"].includes(task.status) ? "正在清洗" : undefined); $("analysis-task-summary").classList.add("hidden");
  taskStatus(task.status, task.status === "succeeded" ? elapsed(task) : "");
  if (task.status !== "succeeded") { resetResult(); state.detail = task; return; }
  if (state.qualityTask !== taskId) {
    const result = await api(route() + "/tasks/" + taskId + "/quality");
    if (epoch !== state.epoch || taskId !== state.task) return;
    renderQuality(result.data.value, task); state.qualityTask = taskId;
    await window.analysisWorkbench?.refreshSources(state.session);
  }
  if (autoExplain && !state.sending && !state.explained.has(taskId)) explain(taskId).catch(error => notice(error.message));
}
function elapsed(task) {
  const times = (task.attempts || []).filter(attempt => attempt.started_at && attempt.ended_at), text = times.length && duration(times[0].started_at, times.at(-1).ended_at);
  return text ? "用了 " + text : "";
}
function renderConfiguration(task) {
  const { rules, metrics, split } = task.configuration, weights = metrics.table_weights;
  const extra = [["quarantine_zip_warnings", "邮编写法少见"], ["quarantine_title_warnings", "片名缺年份"], ["quarantine_encoding_warnings", "疑似乱码"]].filter(([key]) => rules[key]).map(([, text]) => text);
  const values = {
    "方案": task.configuration_name || "默认方案",
    "接受的评分时间": utc(rules.timestamp_min) + " 到 " + utc(rules.timestamp_max),
    "额外隔离": extra.join("、") || "没有",
    "怎样算新评分": utc(metrics.reference_time) + " 之前 " + number(metrics.window_seconds / 86400) + " 天内",
    "三张表的权重": weights ? "用户 " + weights.users + "，电影 " + weights.movies + "，评分 " + weights.ratings : "一样重",
    "训练期截止": utc(split.train_end), "验证期截止": utc(split.validation_end),
  };
  $("task-configuration").replaceChildren(...Object.entries(values).flatMap(([key, value]) => [node("dt", key), node("dd", value)]));
}
async function explain(taskId, attempt = 0) {
  if (taskId !== state.task || state.explained.has(taskId)) return;
  const session = state.session;
  state.explained.add(taskId);
  try { await api(route() + "/tasks/" + taskId + "/explanation", { method: "POST", body: "{}" }); }
  catch (error) {
    if (session !== state.session) return;
    if (error.status === 409 && attempt < 15) {
      state.explained.delete(taskId); setTimeout(() => explain(taskId, attempt + 1), 2000); return;
    }
    notice("清洗已经完成，但没能自动讲解结果：" + error.message);
  }
  if (session === state.session) await loadMessages();
}
const samples = {
  movies: [["片名", item => item.title], ["类型", item => item.genres.map(words.genre).join("、")]],
  users: [["性别", item => item.gender === "F" ? "女" : "男"], ["年龄", item => words.people.age[item.age_code] || "其他"], ["职业", item => words.people.work[item.occupation_code] || "其他"], ["邮编", item => item.zip_code]],
  ratings: [["用户", item => item.user_id], ["电影", item => item.movie_id], ["评分", item => item.rating + " 分"], ["时间", item => utc(item.timestamp)]],
};
// A small tab row over the three tables; `show` draws the chosen one.
function tableTabs(box, order, show) {
  const choose = button => {
    for (const other of box.children) other.setAttribute("aria-pressed", String(other === button));
    show(button.dataset.table);
  };
  box.replaceChildren(...order.map(table => {
    const button = node("button", labels[table]); button.type = "button"; button.dataset.table = table;
    button.addEventListener("click", () => choose(button)); return button;
  }));
  choose(box.firstElementChild);
}
function renderQuality(value, task) {
  const epoch = state.epoch, { before, after } = value, ratings = after.dispositions.ratings, input = before.tables.ratings.rows;
  $("quality").classList.remove("hidden");
  $("summary-retained").textContent = number(after.tables.ratings.rows);
  const parts = [["kept", "留下", after.tables.ratings.rows], ["deduplicated", "去重", ratings.deduplicated || 0], ["quarantined", "隔离", ratings.quarantined || 0]].filter(part => part[2] > 0);
  const share = count => input ? (count / input * 100).toFixed(1) + "%" : "—";
  $("summary-flow").replaceChildren(...parts.map(([kind, label, count]) => {
    const part = node("span", undefined, kind);
    if (count / input > .1) part.append(node("b", label), share(count));
    part.style.flex = count + " 0 0"; part.title = label + " " + number(count) + " 条"; return part;
  }));
  $("summary-flow").setAttribute("aria-label", parts.map(([, label, count]) => label + " " + number(count) + " 条").join("，"));
  $("summary-text").textContent = "原始数据有 " + number(input) + " 条评分，" + parts.slice(1).map(([, label, count]) => label + "了 " + number(count) + " 条").join("，") + "。隔离的记录不会丢，单独存着，可以下载查看。";

  $("metrics").replaceChildren(...Object.entries(dimensions).map(([key, label]) => {
    const a = before.overall[key].score, b = after.overall[key].score;
    const metric = node("div", undefined, "metric"), track = node("div", undefined, "track");
    metric.dataset.dimension = key; track.setAttribute("aria-hidden", "true");
    if (Number.isFinite(a) && Number.isFinite(b)) {
      const link = node("b"); link.style.left = Math.min(a, b) + "%"; link.style.width = Math.abs(b - a) + "%"; track.append(link);
    }
    for (const [v, kind] of [[a, "before"], [b, "after"]]) if (Number.isFinite(v)) { const dot = node("i", undefined, kind); dot.style.left = v + "%"; track.append(dot); }
    const result = node("p"); result.append(node("span", score(a)), node("span", "→", "arrow"), node("strong", score(b)));
    result.firstChild.title = "清洗前"; result.lastChild.title = "清洗后";
    metric.append(node("h4", label), track, result); return metric;
  }));

  tableTabs($("reason-tables"), ["ratings", "users", "movies"], table => renderReasons(value, task, table, epoch));
  $("dispositions").replaceChildren(...["ratings", "users", "movies"].map(table => {
    const d = after.dispositions[table], row = node("tr"), head = node("th", labels[table]); head.scope = "row"; row.append(head);
    for (const count of [before.tables[table].rows, after.tables[table].rows, d.repaired || 0, d.deduplicated || 0, d.quarantined || 0]) row.append(node("td", number(count)));
    return row;
  }));
  renderSplits(value);
  tableTabs($("sample-tables"), ["movies", "users", "ratings"], table => renderSample(task, table, epoch));
  $("downloads").replaceChildren(...task.artifacts.flatMap(artifact => artifact.files.map(file => {
    const link = node("a"), name = words.files[file.name] || "其他结果文件";
    link.append(node("strong", name), node("span", file.name.split(".").pop().toUpperCase() + " · " + fileSize(file.size_bytes)));
    link.href = "/api/v1" + artifactRoute(artifact.ref) + "/download?file_name=" + encodeURIComponent(file.name);
    link.setAttribute("download", file.name); return link;
  })));
  renderMethod(value);
}
function renderReasons(value, task, table, epoch) {
  const entries = Object.entries(value.after.reasons[table]).sort((a, b) => b[1] - a[1]), most = entries[0]?.[1] || 1;
  const warnings = Object.entries(value.after.warnings?.[table] || {});
  $("reasons").replaceChildren(...entries.map(([code, count]) => {
    const item = node("div", undefined, "reason"), button = node("button"), bar = node("i"), view = node("div", undefined, "examples hidden");
    button.type = "button"; button.setAttribute("aria-expanded", "false"); bar.style.width = Math.max(.6, count / most * 100) + "%";
    button.append(node("span", words.rule(code)), node("span", number(count) + " 次"), bar);
    button.addEventListener("click", async () => {
      const open = view.classList.toggle("hidden") === false; button.setAttribute("aria-expanded", String(open));
      if (!open || view.children.length) return;
      view.append(node("p", "正在读取…", "note"));
      try {
        const report = task.artifacts.find(artifact => artifact.kind === "quality_report");
        const result = await api(artifactRoute(report.ref) + "?mode=examples&limit=3&reason=" + encodeURIComponent(table + "/" + code));
        if (epoch !== state.epoch) return;
        view.replaceChildren(...result.data.value.items.map(example => {
          const line = node("p"), others = example.reasons.filter(reason => reason !== code).map(words.rule);
          line.append(node("code", example.raw_preview), node("span", "原始数据第 " + number(example.source_ref.line) + " 行" + (others.length ? "，同时" + others.join("、") : ""))); return line;
        }));
        if (!view.children.length) view.append(node("p", "没有留下例子。", "note"));
      } catch (error) { view.replaceChildren(node("p", error.message, "note")); }
    });
    item.append(button, view); return item;
  }));
  if (!entries.length) $("reasons").append(node("p", "没有发现问题。", "note"));
  if (warnings.length) $("reasons").append(node("p", "另外提醒了 " + warnings.map(([code, count]) => words.rule(code) + " " + number(count) + " 条").join("、") + "。是否隔离由清洗方案决定。", "note"));
}
async function renderSample(task, table, epoch) {
  const box = $("sample"), artifact = task.artifacts.find(item => item.kind === "cleaned_dataset");
  box.dataset.table = table; box.setAttribute("aria-busy", "true");
  try {
    const value = await api(artifactRoute(artifact.ref) + "?mode=sample&limit=5&file_name=" + table + ".jsonl");
    if (epoch !== state.epoch || box.dataset.table !== table) return;
    const element = node("table"), head = node("thead"), row = node("tr"), body = node("tbody");
    for (const [title] of samples[table]) row.append(node("th", title, "text"));
    for (const item of value.data.value.items) { const line = node("tr"); for (const [, get] of samples[table]) line.append(node("td", String(get(item)), "text")); body.append(line); }
    head.append(row); element.append(head, body); box.replaceChildren(element);
  } catch (error) { if (epoch === state.epoch && box.dataset.table === table) box.replaceChildren(node("p", error.message, "note")); }
  finally { if (box.dataset.table === table) box.setAttribute("aria-busy", "false"); }
}
function renderMethod(value) {
  const wrap = node("div", undefined, "table-scroll"), table = node("table"), head = node("thead"), row = node("tr"), body = node("tbody"), list = node("ul");
  for (const [title, kind] of [["通过检查的数量", "text"], ["清洗前"], ["清洗后"]]) row.append(node("th", title, kind));
  const ratio = metric => metric.population === undefined ? "—" : number(metric.passed) + " / " + number(metric.population);
  for (const name of ["ratings", "users", "movies"]) for (const [key, label] of Object.entries(dimensions)) {
    const a = value.before.tables[name].metrics[key], b = value.after.tables[name].metrics[key];
    if (a.population === undefined && b.population === undefined) continue;
    const line = node("tr"); line.append(node("td", labels[name] + " · " + label, "text"), node("td", ratio(a)), node("td", ratio(b))); body.append(line);
  }
  head.append(row); table.append(head, body); wrap.append(table); wrap.tabIndex = 0;
  for (const text of value.limitations) list.append(node("li", words.plain(text)));
  $("method").replaceChildren(node("h4", "分数怎么来的"), node("p", "每一项都是“通过检查的数量 ÷ 应该检查的数量”，再把三张表按权重合起来。时效性只看评分。", "note"), wrap, node("h4", "这些分数说明不了的"), list);
}
function fileSize(bytes) {
  if (!Number.isFinite(bytes)) return "下载";
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}
function renderSplits(value) {
  const { train_end: t1, validation_end: t2 } = value.configuration.split, day = stamp => utc(stamp).slice(0, 10);
  const parts = [["train", "训练集", "到 " + day(t1) + " 为止"], ["validation", "验证集", day(t1) + " 之后到 " + day(t2)], ["test", "测试集", day(t2) + " 之后"]];
  const bar = node("div", undefined, "split-bar"), legend = node("div", undefined, "split-legend"); bar.setAttribute("aria-hidden", "true");
  for (const [key, name, when] of parts) {
    const count = value.after.splits[key] || 0, part = node("i", undefined, key), item = node("p", undefined, key);
    part.style.flex = count + " 0 0"; if (count) bar.append(part);
    item.append(node("span", name), node("strong", number(count), "figure"), node("small", when)); legend.append(item);
  }
  $("splits").replaceChildren(bar, legend);
}
$("chat-form").addEventListener("submit", event => { event.preventDefault(); send($("prompt").value).catch(error => notice(error.message)); });
$("prompt").addEventListener("keydown", event => { if ((event.ctrlKey || event.metaKey) && event.key === "Enter") { event.preventDefault(); $("chat-form").requestSubmit(); } });
$("suggest-run").addEventListener("click", () => { $("prompt").value = "请使用当前选择的清洗方案清洗 MovieLens 1M，评估前后五维质量，并说明处理的问题与局限。"; $("prompt").focus(); });
$("suggest-explain").addEventListener("click", () => { $("prompt").value = "请读取当前任务的实际指标，解释分数变化和数据处置，并说明哪些问题仍无法核实。"; $("prompt").focus(); });
$("new-session").addEventListener("click", () => document.body.classList.contains("is-start") && !state.sending ? $("prompt").focus() : newSession().catch(error => notice(error.message)));
$("refresh").addEventListener("click", () => { state.qualityTask = null; refreshTasks(false); loadMessages().catch(error => notice(error.message)); });
$("task-select").addEventListener("change", () => { state.task = $("task-select").value || null; state.epoch++; resetResult(true); if (state.task) loadTask(false).catch(error => notice(error.message)); });
$("open-result").addEventListener("click", () => showResult(true, true));
$("close-result").addEventListener("click", () => { showResult(false, true); $("open-result").focus(); });
$("open-menu").addEventListener("click", () => { $("open-menu").setAttribute("aria-expanded", String(document.body.classList.toggle("menu-open"))); });
document.querySelector(".rail").addEventListener("click", event => { if (event.target.closest("button:not(#open-menu),a")) { document.body.classList.remove("menu-open"); $("open-menu").setAttribute("aria-expanded", "false"); } });
for (const poster of document.querySelectorAll(".poster")) poster.addEventListener("click", () => {
  if (poster.dataset.kind === "clean") { window.analysisWorkbench?.start(null); $("suggest-run").click(); }
  else window.analysisWorkbench?.start({ predict: "classification", cluster: "clustering", reduce: "reduction" }[poster.dataset.kind]).catch(error => notice(error.message));
});
async function loadRecent() {
  const items = [];
  // Conversations with neither a question nor a result are not worth listing.
  for (let offset = 0; offset < 100 && items.length < 7; offset += 25) {
    const page = await api("/sessions?offset=" + offset + "&limit=25");
    items.push(...page.items.filter(item => item.message_count || item.task_count)); if (!page.has_more) break;
  }
  $("recent-sessions").replaceChildren(...items.slice(0, 7).map(item => {
    const button = node("button", words.plain(item.preview || item.title).trim().split("\n")[0] || "没有标题的对话"); button.type = "button";
    button.dataset.sessionId = item.session_id; button.setAttribute("aria-current", String(item.session_id === state.session));
    button.addEventListener("click", () => openSession(item.session_id).catch(error => notice(error.message)));
    return button;
  }));
  $("recent-title").classList.toggle("hidden", !items.length);
}
function updateModelState(status) {
  $("model-state").textContent = status.model_configured ? "由 " + (status.model_name || status.backup_model_name || "已配置的模型") + " 回答" : "还没有配置模型";
}
(async () => {
  sending(true, "正在准备…");
  const status = await api("/status");
  updateModelState(status);
  const requested = new URLSearchParams(location.search).get("session"), last = localStorage.getItem("movielens-session");
  if (requested) {
    try { await openSession(requested); return; }
    catch (error) { if (error.status !== 404) throw error; }
  }
  // Opening the site starts clean; an unused conversation from last time is reused rather than left behind.
  if (last) {
    const path = "/sessions/" + encodeURIComponent(last);
    const unused = await Promise.all([api(path + "/messages?offset=0"), api(path + "/tasks")]).then(pages => pages.every(page => !page.items.length), () => false);
    if (unused) { await openSession(last); return; }
  }
  await newSession();
})().catch(error => notice(error.message));
