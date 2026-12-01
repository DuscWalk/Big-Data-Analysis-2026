"use strict";
(() => {
  const names = {
    decision_tree: "决策树",
    svm: "SVM",
    kmeans: "K-Means",
    dbscan: "DBSCAN",
    pca: "PCA",
    svd: "截断 SVD",
  };
  const pairs = {
    decision_tree: "svm",
    svm: "decision_tree",
    kmeans: "dbscan",
    dbscan: "kmeans",
    pca: "svd",
    svd: "pca",
  };
  const taskAlgorithms = {
    classification: ["decision_tree", "svm"],
    clustering: ["kmeans", "dbscan"],
    reduction: ["pca", "svd"],
  };
  const algorithmTask = Object.fromEntries(
    Object.entries(taskAlgorithms).flatMap(([task, algorithms]) =>
      algorithms.map((algorithm) => [algorithm, task]),
    ),
  );
  const phases = {
    "analysis.features": "构建训练期特征",
    "analysis.classification": "训练并选择分类参数",
    "analysis.test": "评价测试集表现",
    "analysis.clustering": "分析用户群体",
    "analysis.reduction": "拟合降维方法",
    "analysis.publish": "整理分析结果",
    "verify-source": "核对清洗数据",
    "build-features": "构建训练期特征",
    "fit-and-evaluate": "训练并评价",
    "publish-analysis": "整理分析结果",
    published: "分析完成",
  };
  let attachment = null,
    dataFailure = null,
    comparison = false,
    uploading = false,
    generation = 0;
  const key = (session) => "movielens-analysis-attachment-" + session;
  const selection = () =>
    attachment
      ? {
          dataset_ref: attachment.dataset_ref,
          task_type: $("analysis-kind").value,
          automatic: !$("analysis-method").value,
          algorithms: !$("analysis-method").value
            ? [...taskAlgorithms[$("analysis-kind").value]]
            : [
                $("analysis-method").value,
                ...(comparison ? [$("analysis-second").value] : []),
              ],
        }
      : null;
  const fmt = (value) => (Number.isFinite(value) ? value.toFixed(4) : "不适用");
  function table(headings, rows) {
    const wrap = node("div", undefined, "table-scroll"),
      result = node("table"),
      head = node("tr"),
      body = node("tbody");
    headings.forEach((text) => head.append(node("th", text)));
    const thead = node("thead");
    thead.append(head);
    result.append(thead, body);
    for (const row of rows) {
      const tr = node("tr");
      row.forEach((value) => tr.append(node("td", String(value ?? "—"))));
      body.append(tr);
    }
    wrap.append(result);
    return wrap;
  }
  function save() {
    if (state.session)
      localStorage.setItem(
        key(state.session),
        JSON.stringify(
          attachment
            ? {
                ...attachment,
                algorithms: selection().algorithms,
                automatic: selection().automatic,
                task_type: selection().task_type,
              }
            : null,
        ),
      );
  }
  function populateMethods(task, selected = "") {
    $("analysis-kind").value = task;
    $("analysis-method").replaceChildren(
      new Option("未指定 · 自动对比两种", ""),
      ...taskAlgorithms[task].map(
        (algorithm) => new Option(names[algorithm], algorithm),
      ),
    );
    $("analysis-method").value = selected;
  }
  function fillExample() {
    if (!attachment) return;
    const chosen = selection(),
      prefix =
        chosen.algorithms.length === 2
          ? "请对比" + chosen.algorithms.map((a) => names[a]).join("和")
          : "请用" + names[chosen.algorithms[0]];
    const examples = {
      classification: "预测用户 670 对电影 11 是否会给高分，并说明结果。",
      clustering: "分析用户 670、671 的群体归属与观影偏好。",
      reduction:
        "将用户画像降到 2 维，展示前 30 名用户的分布并评价信息保留效果。",
    };
    $("prompt").value = prefix + "，" + examples[chosen.task_type];
  }
  function methods(example = false) {
    const automatic = !$("analysis-method").value;
    const second =
      pairs[
        $("analysis-method").value ||
          taskAlgorithms[$("analysis-kind").value][0]
      ];
    $("analysis-second").replaceChildren(new Option(names[second], second));
    $("analysis-compare-row").classList.toggle(
      "hidden",
      automatic || !comparison,
    );
    $("analysis-compare").classList.toggle("hidden", automatic || comparison);
    $("analysis-auto-note").classList.toggle("hidden", !automatic);
    $("analysis-auto-note").textContent =
      "Agent 将调用" +
      taskAlgorithms[$("analysis-kind").value].map((a) => names[a]).join("与") +
      "对比";
    $("analysis-compare").setAttribute("aria-pressed", String(comparison));
    const prompts = {
      decision_tree: "例如：预测用户 670 对电影 11 是否会给高分",
      svm: "例如：预测用户 670 对电影 11 是否会给高分",
      kmeans: "例如：分析用户 670、671 属于什么群体",
      dbscan: "例如：分析用户 670、671 是否为噪声点",
      pca: "例如：降到二维，展示用户分布并评价效果",
      svd: "例如：降到二维，展示用户分布并评价效果",
    };
    $("prompt").placeholder = attachment
      ? prompts[
          $("analysis-method").value ||
            taskAlgorithms[$("analysis-kind").value][0]
        ]
      : "提出一个问题，或发起一次清洗…";
    $("context-caption").textContent = attachment
      ? (automatic ? "未指定算法 · 自动对比 " : "已附清洗数据 · ") +
        selection()
          .algorithms.map((a) => names[a])
          .join("与")
      : "提出清洗请求，或拖入清洗数据开始分析";
    save();
    if (example) fillExample();
  }
  function setAttachment(value, persist = true) {
    const wasRejected = !!dataFailure;
    dataFailure = null;
    if (wasRejected) {
      $("data-failure-message")?.remove();
      resetResult(true);
    }
    $("agent-attachment").classList.remove("invalid-data");
    attachment = value;
    $("agent-attachment").classList.toggle("hidden", !value);
    $("analysis-methods").classList.toggle("hidden", !value);
    $("agent-data-drop").classList.toggle("hidden", !!value);
    document
      .querySelector(".governance-selection")
      .classList.toggle("hidden", !!value);
    document.querySelector(".suggestions").classList.toggle("hidden", !!value);
    $("assistant").classList.toggle("has-data", !!value);
    if (value) {
      $("attached-name").textContent = value.label || "MovieLens 清洗数据";
      $("attached-count").textContent =
        number(value.rows.ratings) +
        " 条评分 · " +
        number(value.rows.users) +
        " 名用户";
      const automatic = value.automatic || !value.algorithms?.length;
      populateMethods(
        value.task_type ||
          algorithmTask[value.algorithms?.[0]] ||
          "classification",
        automatic ? "" : value.algorithms[0],
      );
      comparison = !automatic && value.algorithms?.length === 2;
    } else {
      comparison = false;
      populateMethods("classification");
    }
    methods(persist && !!value);
    if (wasRejected && value) {
      $("quality-empty").classList.add("hidden");
      $("analysis-task-summary").classList.remove("hidden");
      $("analysis-task-summary").replaceChildren(
        node("h2", "数据已就绪"),
        node("p", "选择一种方法并向 Agent 提问。", "field-help"),
      );
      $("task-status").replaceChildren(
        node("span", "就绪", "badge succeeded"),
        node("span", "数据检查通过，等待提问"),
      );
    }
    if (persist) save();
  }
  function failData(error, label = "清洗数据 ZIP") {
    setAttachment(null);
    dataFailure = { ...error, label };
    $("agent-attachment").classList.remove("hidden");
    $("agent-attachment").classList.add("invalid-data");
    $("attached-name").textContent = label;
    $("attached-count").textContent =
      error.code === "DATA_VERSION_MISMATCH"
        ? "版本不一致 · 无法分析"
        : error.code === "DATA_MISSING"
          ? "数据缺失 · 无法分析"
          : "数据不可用 · 无法分析";
    document.querySelector(".governance-selection").classList.add("hidden");
    document.querySelector(".suggestions").classList.add("hidden");
    $("prompt").placeholder = "补齐同一版本的清洗数据后才能运行";
    renderFailure();
    $("send").disabled = true;
  }
  function renderFailure() {
    if (!dataFailure) return;
    document.body.classList.add("analysis-view");
    $("overview").classList.add("analysis-overview");
    $("overview-state").textContent = "前置检查未通过";
    $("context-caption").textContent = "前置数据不可用 · 尚未调用算法";
    $("task-status").replaceChildren(
      node("span", "未开始", "badge failed"),
      node("span", "请补齐或替换清洗数据"),
    );
    $("quality").classList.add("hidden");
    $("quality-empty").classList.add("hidden");
    const box = $("analysis-task-summary");
    box.classList.remove("hidden");
    box.replaceChildren(
      node(
        "h2",
        dataFailure.code === "DATA_MISSING"
          ? "数据缺失，无法开始分析"
          : "数据校验失败，无法开始分析",
      ),
      node("p", dataFailure.message, "data-error-message"),
      node(
        "p",
        "本次输入未提交计算，没有生成预测、分群或降维结果。",
        "field-help",
      ),
    );
    if (!$("data-failure-message")) {
      const message = node("article", undefined, "message failed");
      message.id = "data-failure-message";
      message.append(
        node("div", "数据检查", "role"),
        node("div", dataFailure.message, "body"),
      );
      $("messages").querySelector(".empty")?.remove();
      $("messages").append(message);
    }
  }
  async function attach(ref, label) {
    if (state.sending || uploading) return;
    const session = state.session;
    sending(true, "正在核对清洗数据…");
    $("upload-feedback").textContent = "正在核对清洗数据…";
    try {
      const value = await api(
        "/sessions/" + encodeURIComponent(session) + "/analysis/attachments",
        { method: "POST", body: JSON.stringify({ dataset_ref: ref }) },
      );
      if (session !== state.session) return;
      setAttachment({ ...value, label });
      notice("");
      $("prompt").focus();
    } catch (error) {
      if (session === state.session) {
        failData(
          error.body?.detail || {
            code: "DATA_UNAVAILABLE",
            message: error.message,
          },
          label,
        );
        notice("");
      }
    } finally {
      if (session === state.session) {
        $("upload-feedback").textContent = "";
        sending(false);
      }
    }
  }
  async function upload(file) {
    if (state.sending || uploading) return;
    if (!file.name.toLowerCase().endsWith(".zip")) {
      notice("请拖入清洗数据 ZIP，或拖入左侧的清洗结果卡片。");
      return;
    }
    if (file.size > 128 * 1024 * 1024) {
      notice("压缩包不能超过 128 MB。");
      return;
    }
    const session = state.session;
    setAttachment(null);
    uploading = true;
    sending(true, "上传并核对清洗数据…");
    notice("");
    $("upload-feedback").textContent = "正在上传并核对数据…";
    try {
      const response = await fetch(
        "/api/v1/sessions/" + encodeURIComponent(session) + "/analysis/uploads",
        {
          method: "POST",
          headers: { "Content-Type": "application/zip" },
          body: file,
        },
      );
      const value = await response.json();
      if (!response.ok) {
        const error = new Error(
          typeof value.detail === "string"
            ? value.detail
            : value.detail?.message || "数据上传未完成。",
        );
        error.code = value.detail?.code || "DATA_UNAVAILABLE";
        throw error;
      }
      if (session !== state.session) return;
      setAttachment({ ...value, label: file.name });
      await refreshSources(session);
      $("prompt").focus();
    } catch (error) {
      if (session === state.session) {
        failData(
          { code: error.code || "DATA_UNAVAILABLE", message: error.message },
          file.name,
        );
        notice("");
      }
    } finally {
      uploading = false;
      if (session === state.session) {
        sending(false);
        $("upload-feedback").textContent = "";
        $("data-file").value = "";
      }
    }
  }
  async function attachDemo(demoId) {
    if (state.sending || uploading) return;
    const session = state.session;
    sending(true, "正在读取失败示例数据…");
    let file;
    try {
      const response = await fetch(
        "/api/v1/analysis/failure-demos/" +
          encodeURIComponent(demoId) +
          "/download",
      );
      if (!response.ok) throw new Error("失败示例数据不可用，请刷新后重试。");
      file = new File([await response.blob()], "missing-ratings.zip", {
        type: "application/zip",
      });
    } catch (error) {
      if (session === state.session) notice(error.message);
    } finally {
      if (session === state.session) sending(false);
    }
    if (file && session === state.session) await upload(file);
  }
  async function refreshSources(session) {
    const current = ++generation;
    const [sourcePage, demoPage] = await Promise.all([
      api("/analysis/sources"),
      api("/analysis/failure-demos"),
    ]);
    const sources = sourcePage.items.filter(
      (source) => !source.development_only,
    );
    const page = await api(
      "/sessions/" + encodeURIComponent(session) + "/tasks",
    );
    const owned = await Promise.all(
      page.items
        .filter(
          (t) => t.workflow === "governance.v1" && t.status === "succeeded",
        )
        .slice(0, 8)
        .map((t) =>
          api(
            "/sessions/" + encodeURIComponent(session) + "/tasks/" + t.task_id,
          ),
        ),
    );
    for (const task of owned)
      for (const artifact of task.artifacts || []) {
        if (
          artifact.kind === "cleaned_dataset" &&
          !sources.some(
            (s) =>
              JSON.stringify(s.dataset_ref) === JSON.stringify(artifact.ref),
          )
        )
          sources.push({ dataset_ref: artifact.ref });
      }
    if (current !== generation || session !== state.session) return;
    const box = $("cleaned-data-list");
    box.replaceChildren();
    if (!sources.length)
      box.append(
        node(
          "p",
          "清洗完成后，这里会出现数据卡；也可以把清洗数据 ZIP 拖到右侧 Agent。",
          "field-help",
        ),
      );
    for (const source of sources) {
      const label =
        source.quality_evidence_kind === "archived_verification_summary"
          ? "云端清洗数据"
          : "本地清洗数据";
      const card = node("article", undefined, "cleaned-data-card");
      card.draggable = true;
      const title = node("div");
      title.append(
        node("strong", label),
        node(
          "p",
          source.rows
            ? number(source.rows.ratings) +
                " 条评分 · " +
                number(source.rows.users) +
                " 名用户 · " +
                number(source.rows.movies) +
                " 部电影"
            : "已完成清洗 · 可用于分析",
          "field-help",
        ),
      );
      const use = node("button", "使用数据", "secondary");
      use.type = "button";
      use.addEventListener("click", () => attach(source.dataset_ref, label));
      card.addEventListener("dragstart", (event) => {
        event.dataTransfer.setData(
          "application/x-movielens-cleaned",
          JSON.stringify(source.dataset_ref),
        );
        event.dataTransfer.effectAllowed = "copy";
      });
      card.append(node("span", "⠿", "drag-handle"), title, use);
      box.append(card);
    }
    for (const demo of demoPage.items) {
      const card = node(
        "article",
        undefined,
        "cleaned-data-card failure-data-card",
      );
      card.draggable = true;
      const title = node("div");
      title.append(
        node("strong", demo.label),
        node("p", demo.description, "field-help"),
      );
      const use = node("button", "使用示例", "secondary");
      use.type = "button";
      use.addEventListener("click", () => attachDemo(demo.demo_id));
      card.addEventListener("dragstart", (event) => {
        event.dataTransfer.setData(
          "application/x-movielens-demo",
          demo.demo_id,
        );
        event.dataTransfer.effectAllowed = "copy";
      });
      card.append(node("span", "⠿", "drag-handle"), title, use);
      box.append(card);
    }
  }
  async function openSession(session) {
    latestOutput = null;
    analysisMessages = [];
    messageBindings.clear();
    resultGeneration++;
    generation++;
    let saved;
    try {
      saved = JSON.parse(localStorage.getItem(key(session)));
    } catch {}
    setAttachment(saved || null, false);
    try {
      const server = (
        await api(
          "/sessions/" + encodeURIComponent(session) + "/analysis/attachment",
        )
      ).attachment;
      if (session !== state.session) return;
      if (server?.status === "rejected") failData(server.error);
      else if (server?.status === "ready")
        setAttachment({
          ...server.source,
          ...(saved?.dataset_ref?.version === server.source.dataset_ref.version
            ? {
                algorithms: saved.algorithms,
                label: saved.label,
                automatic: saved.automatic,
                task_type: saved.task_type,
              }
            : {}),
        });
      else if (server?.status === "empty") setAttachment(null);
      await refreshSources(session);
    } catch (error) {
      if (session === state.session) notice(error.message);
    }
  }
  async function waitTask(session, taskId) {
    while (session === state.session) {
      const task = await api(
        "/sessions/" + encodeURIComponent(session) + "/tasks/" + taskId,
      );
      if (task.status === "succeeded") return;
      if (["failed", "unknown"].includes(task.status))
        throw new Error("分析未完成：" + (task.error || "请检查数据后重试"));
      sending(
        true,
        task.status === "queued"
          ? "正在准备所选方法…"
          : phases[task.stage] || "正在分析…",
      );
      await loadTask(false);
      await new Promise((resolve) => setTimeout(resolve, 2000));
    }
  }
  async function send(content) {
    if (dataFailure) {
      renderFailure();
      return;
    }
    if (state.sending || uploading || !content.trim()) return;
    const session = state.session,
      chosen = selection();
    if (!chosen) return;
    state.inflight.add(session);
    sending(true, "Agent 正在理解问题并调用所选方法…");
    notice("");
    let taskId = state.detail?.workflow === "analysis.v2" ? state.task : null;
    const pendingKey = "movielens-analysis-pending-" + session;
    try {
      for (
        let attempt = 0;
        attempt < 3 && session === state.session;
        attempt++
      ) {
        let previous;
        try {
          previous = JSON.parse(localStorage.getItem(pendingKey));
        } catch {}
        const payload =
          previous?.content === content &&
          previous?.task_id === taskId &&
          JSON.stringify(previous?.analysis_selection) ===
            JSON.stringify(chosen)
            ? previous
            : {
                request_id:
                  (attempt ? "analysis-resume:" : "analysis:") +
                  crypto.randomUUID(),
                content,
                task_id: taskId,
                analysis_selection: chosen,
              };
        localStorage.setItem(pendingKey, JSON.stringify(payload));
        const response = await api(
          "/sessions/" + encodeURIComponent(session) + "/analysis/messages",
          { method: "POST", body: JSON.stringify(payload) },
        );
        localStorage.removeItem(pendingKey);
        if (session !== state.session) return;
        taskId = response.task_ids?.at(-1) || taskId;
        const calls = await api(
          "/sessions/" +
            encodeURIComponent(session) +
            "/messages/" +
            response.message_id +
            "/calls",
        );
        // The tool's task is authoritative when the Agent reused another fitted model.
        const queried = calls.items
          .filter(
            (c) =>
              c.result?.status === "completed" &&
              c.arguments?.task_id &&
              /^(classification|clustering|reduction)\.|^analysis.report$/.test(
                c.tool_name,
              ),
          )
          .at(-1);
        if (queried) taskId = queried.arguments.task_id;
        if (taskId) {
          state.task = taskId;
          state.epoch++;
          if (
            !Array.from($("task-select").options).some(
              (option) => option.value === taskId,
            )
          )
            $("task-select").replaceChildren(
              new Option("分析任务 · 正在处理", taskId),
            );
          $("task-select").value = taskId;
        }
        await loadMessages();
        if (response.response_origin === "application_receipt" && taskId) {
          await waitTask(session, taskId);
          continue;
        }
        clearSubmittedDraft(session, content);
        await refreshTasks(false);
        return;
      }
      if (session === state.session)
        throw new Error("Agent 尚未给出结果，请重试这条问题。");
    } catch (error) {
      if (session === state.session) notice(error.message);
    } finally {
      state.inflight.delete(session);
      if (session === state.session) {
        sending(false);
        await loadMessages();
        await refreshTasks(false);
      }
    }
  }
  let latestOutput = null,
    analysisMessages = [],
    resultGeneration = 0;
  const messageBindings = new Map();
  async function decorate(container, item, session) {
    const meta = item.metadata;
    if (
      meta.response_origin !== "evidence_rendered" &&
      !meta.analysis_errors?.length &&
      item.status !== "failed"
    )
      return;
    let records = meta.analysis_results,
      reports = meta.analysis_reports,
      failures =
        meta.analysis_errors ||
        (meta.error ? [{ operation: "Agent 调用", error: meta.error }] : []);
    if (!records || !reports) {
      const calls = (
        await api(
          "/sessions/" +
            encodeURIComponent(session) +
            "/messages/" +
            item.message_id +
            "/calls",
        )
      ).items;
      records =
        records ||
        calls
          .filter(
            (c) =>
              c.result?.status === "completed" &&
              /^(classification|clustering|reduction)\./.test(c.tool_name),
          )
          .map((c) => ({
            operation: c.tool_name,
            arguments: c.arguments,
            value: c.result.data.value,
          }));
      reports =
        reports ||
        calls
          .filter(
            (c) =>
              c.result?.status === "completed" &&
              c.tool_name === "analysis.report",
          )
          .map((c) => ({ arguments: c.arguments, value: c.result.data.value }));
      if (!failures.length)
        failures = calls
          .filter(
            (c) =>
              /^(classification|clustering|reduction)\./.test(c.tool_name) &&
              c.result?.error,
          )
          .map((c) => ({ operation: c.tool_name, error: c.result.error }));
    }
    const reportCache = new Map();
    for (const record of records) {
      const value = record.value;
      value.parameters = value.parameters || value.evaluation?.parameters;
      if (/^reduction\./.test(record.operation) && !value.original_clustering) {
        try {
          const taskId = record.arguments.task_id;
          if (!reportCache.has(taskId))
            reportCache.set(
              taskId,
              (
                await api(
                  "/sessions/" +
                    encodeURIComponent(session) +
                    "/tasks/" +
                    taskId +
                    "/analysis",
                )
              ).report,
            );
          const report = reportCache.get(taskId),
            comparator = report.configuration.comparison_clusterer || "kmeans";
          value.original_clustering = {
            [comparator]: report.clustering[comparator],
          };
        } catch {
          value.original_clustering = {};
        }
      }
    }
    const taskIds = [
      ...new Set([
        ...records.map((r) => r.arguments.task_id),
        ...reports.map((r) => r.arguments.task_id),
        ...(meta.task_ids || []),
      ]),
    ];
    messageBindings.set(item.message_id, taskIds);
    if (records.length || failures.length)
      latestOutput = {
        session,
        messageId: item.message_id,
        records,
        failures,
        taskIds,
        selection: meta.analysis_selection,
      };
    if (records.length) {
      const body = container.querySelector(".body");
      body.replaceChildren(
        node("p", "分析已完成，完整结果已展示在左侧分析结果区。"),
      );
      const link = node("a", "查看分析结果", "result-location");
      link.href = "#analysis-task-summary";
      body.append(link);
    }
  }
  function acceptMessages(items, session) {
    if (session === state.session) analysisMessages = items;
  }
  function narrativeFor(taskId) {
    return [...analysisMessages]
      .reverse()
      .find(
        (item) =>
          item.role === "assistant" &&
          (item.task_id === taskId ||
            messageBindings.get(item.message_id)?.includes(taskId) ||
            item.metadata?.task_ids?.includes(taskId)) &&
          item.metadata?.response_origin !== "application_receipt",
      );
  }
  function compactConversation(taskId) {
    for (const item of analysisMessages) {
      if (
        item.role !== "assistant" ||
        !(
          item.task_id === taskId ||
          messageBindings.get(item.message_id)?.includes(taskId) ||
          item.metadata?.task_ids?.includes(taskId)
        )
      )
        continue;
      const container = [...$("messages").children].find(
        (e) => e.dataset.messageId === item.message_id,
      );
      if (!container || item.status === "failed") continue;
      const body = container.querySelector(".body");
      const summary =
        item.metadata?.response_origin === "evidence_rendered"
          ? "分析已完成，完整结果与说明见左侧分析结果区。"
          : item.content.replace(/\*\*|^#{1,4}\s+/gm, "").slice(0, 140) +
            (item.content.length > 140 ? "…" : "");
      body.replaceChildren(node("p", summary));
      const link = node("a", "查看完整分析结果", "result-location");
      link.href = "#analysis-task-summary";
      body.append(link);
    }
  }
  async function renderTask(task, epoch) {
    const render = ++resultGeneration,
      session = state.session;
    const current = () =>
      render === resultGeneration &&
      epoch === state.epoch &&
      session === state.session &&
      task.task_id === state.task;
    document.body.classList.add("analysis-view");
    $("overview").classList.add("analysis-overview");
    $("overview-state").textContent = statuses[task.status];
    $("task-status").replaceChildren(
      node("span", statuses[task.status], "badge " + task.status),
      node("span", phases[task.stage] || "正在准备所选方法…"),
    );
    const box = $("analysis-task-summary"),
      heading = node("div", undefined, "analysis-result-heading");
    heading.append(
      node(
        "h2",
        task.status === "succeeded"
          ? "分析结果"
          : task.status === "failed"
            ? "分析失败"
            : task.status === "unknown"
              ? "任务状态待核查"
              : "正在分析",
      ),
    );
    box.replaceChildren(heading);
    if (task.status !== "succeeded") {
      box.append(
        node(
          "p",
          "当前环节：" + (phases[task.stage] || task.stage || "等待后台开始"),
          "field-help",
        ),
      );
      if (["failed", "unknown"].includes(task.status))
        box.append(
          node(
            "p",
            task.error || "执行记录尚未确认，请刷新核查；本次未生成分析结果。",
            "data-error-message",
          ),
        );
      const progress = node("ul", undefined, "analysis-stage-list");
      for (const attempt of task.attempts || [])
        progress.append(
          node(
            "li",
            (phases[attempt.stage] || attempt.stage) +
              " · " +
              (statuses[attempt.status] || attempt.status) +
              (attempt.progress?.message
                ? " · " + attempt.progress.message
                : ""),
          ),
        );
      if (progress.children.length) box.append(progress);
      return;
    }
    const value = await api(
      "/sessions/" +
        encodeURIComponent(session) +
        "/tasks/" +
        task.task_id +
        "/analysis",
    );
    if (!current()) return;
    const report = value.report,
      presentation = window.analysisPresentation;
    const output =
      latestOutput?.session === session &&
      (latestOutput.taskIds.includes(task.task_id) ||
        (!latestOutput.taskIds.length && latestOutput.failures.length))
        ? latestOutput
        : null;
    const records =
      output?.records.filter(
        (record) =>
          record.value.dataset_ref.artifact_id ===
            report.dataset_ref.artifact_id &&
          record.value.dataset_ref.version === report.dataset_ref.version,
      ) || [];
    const selected = records.length
      ? [...new Set(records.map((record) => record.value.algorithm))]
      : output?.failures.length
        ? []
        : output?.selection?.algorithms ||
          report.configuration.algorithms ||
          Object.keys(report.classification).concat(
            Object.keys(report.clustering),
            Object.keys(report.reduction),
          );
    if (output?.failures.length) {
      heading.querySelector("h2").textContent = records.length
        ? "部分分析结果"
        : "查询未完成";
      $("task-status").replaceChildren(
        node("span", records.length ? "部分完成" : "查询失败", "badge failed"),
        node("span", "模型任务已完成；本次查询的问题见下方说明。"),
      );
    }
    const actions = node("div", undefined, "analysis-actions"),
      view = node("button", "查看评价报告", "secondary");
    view.type = "button";
    view.addEventListener("click", () =>
      presentation.openReport(session, task.task_id),
    );
    actions.append(view);
    const reportUrl =
      "/api/v1/sessions/" +
      encodeURIComponent(session) +
      "/tasks/" +
      encodeURIComponent(task.task_id) +
      "/analysis/report.html";
    const open = node("a", "打开完整报告（可打印）"),
      html = node("a", "下载报告（HTML）");
    open.href = reportUrl;
    open.target = "_blank";
    open.rel = "noopener";
    html.href = reportUrl + "?download=true";
    html.download = "movielens-report-" + task.task_id.slice(0, 12) + ".html";
    actions.append(open, html);
    const exports = node("details", undefined, "analysis-exports"),
      files = node("div", undefined, "analysis-actions");
    exports.append(node("summary", "导出结果与源数据"), files);
    if (records.length)
      files.append(presentation.resultDownload(session, output.messageId));
    for (const artifact of task.artifacts)
      for (const file of artifact.files)
        if (
          [
            "report.md",
            "report.json",
            "users.jsonl",
            ...selected
              .filter((a) => ["pca", "svd"].includes(a))
              .map((a) => a + ".svg"),
          ].includes(file.name)
        ) {
          const labels = {
            "report.md": "下载报告（Markdown）",
            "report.json": "下载完整评价（JSON）",
            "users.jsonl": "获取用户画像与群体结果（JSONL）",
            "pca.svg": "下载 PCA 图",
            "svd.svg": "下载 SVD 图",
          };
          const link = node("a", labels[file.name]);
          link.download = file.name;
          link.href =
            "/api/v1/sessions/" +
            encodeURIComponent(session) +
            "/artifacts/" +
            encodeURIComponent(artifact.ref.artifact_id) +
            "/versions/" +
            encodeURIComponent(artifact.ref.version) +
            "/files/" +
            encodeURIComponent(file.name);
          files.append(link);
          if (file.name.endsWith(".svg")) {
            const preview = node(
              "a",
              "打开 " + names[file.name.split(".")[0]] + " 图",
            );
            preview.href = link.href + "?view=true";
            preview.target = "_blank";
            preview.rel = "noopener";
            actions.append(preview);
          }
        }
    heading.append(actions);
    box.append(exports);
    const narrative = narrativeFor(task.task_id);
    for (const failure of output?.failures || [])
      box.append(
        node(
          "p",
          (names[failure.operation.split(".")[1]] || failure.operation) +
            "：" +
            failure.error.message,
          "data-error-message",
        ),
      );
    const reducers = selected.filter(
      (algorithm) => algorithm === "pca" || algorithm === "svd",
    );
    const plots = node("section", undefined, "analysis-visualizations");
    plots.id = "analysis-visualizations";
    if (reducers.length) {
      plots.append(
        node("h3", "二维可视化"),
        node(
          "p",
          "直接展示实际降维坐标；每张图均标明用户范围、群体颜色和分量轴。",
          "field-help",
        ),
      );
      box.append(plots);
    }
    const plotGrid = node("div", undefined, "analysis-plots");
    plots.append(plotGrid);
    const queryResults = node("section", undefined, "analysis-query-results");
    box.append(queryResults);
    for (const algorithm of selected) {
      const matches = records.filter(
          (record) => record.value.algorithm === algorithm,
        ),
        item =
          report.classification[algorithm] ||
          report.clustering[algorithm] ||
          report.reduction[algorithm];
      if (
        (output?.failures || []).some(
          (f) => f.operation.split(".")[1] === algorithm,
        ) &&
        !matches.length
      )
        continue;
      if (matches.length)
        for (const record of matches)
          queryResults.append(presentation.renderResult(record.value, false));
      else if (item)
        queryResults.append(
          presentation.renderSummary(
            algorithm,
            item,
            report,
            value.artifact_ref,
          ),
        );
    }
    if (!selected.length)
      queryResults.append(
        node(
          "p",
          output?.failures.length
            ? "本次查询未生成分析结果。"
            : "当前任务没有可展示的分析结果。",
          "field-help",
        ),
      );
    box.append(
      presentation.experiment(
        report,
        selected.filter(
          (a) =>
            !output?.failures?.some((f) => f.operation.split(".")[1] === a),
        ),
        records,
      ),
      presentation.evidence(report, selected, records, value.artifact_ref),
    );
    if (narrative)
      box.append(
        node(
          "h3",
          narrative.metadata?.response_origin === "evidence_rendered"
            ? "分析结论"
            : "Agent 说明",
        ),
        presentation.explanation(narrative.content),
      );
    compactConversation(task.task_id);
    await Promise.all(
      reducers.map(async (algorithm) => {
        const record = records.find((r) => r.value.algorithm === algorithm),
          taskId = record?.arguments.task_id || task.task_id,
          evaluation = record?.value.evaluation || report.reduction[algorithm],
          holder = node("div");
        plotGrid.append(holder);
        holder.append(
          node(
            "p",
            "正在读取 " + names[algorithm] + " 的已发布坐标…",
            "field-help",
          ),
        );
        try {
          let first = null,
            items = [],
            offset = 0;
          while (true) {
            const data = await api(
              "/sessions/" +
                encodeURIComponent(session) +
                "/tasks/" +
                taskId +
                "/analysis/visualization?algorithm=" +
                algorithm +
                "&offset=" +
                offset,
            );
            if (!current()) return;
            first = first || data;
            items.push(...data.items);
            if (!data.has_more) break;
            offset += data.items.length;
          }
          if (!current()) return;
          holder.replaceChildren(
            presentation.plotPanel({ ...first, items }, evaluation),
          );
        } catch (error) {
          if (current())
            holder.replaceChildren(
              node(
                "p",
                names[algorithm] + " 二维图不可用：" + error.message,
                "data-error-message",
              ),
            );
        }
      }),
    );
  }
  $("attach-data").addEventListener("click", () => $("data-file").click());
  $("data-file").addEventListener("change", (event) => {
    if (event.target.files[0]) upload(event.target.files[0]);
  });
  $("remove-data").addEventListener("click", () => {
    if (!state.sending) {
      setAttachment(null);
      resetResult();
      sending(false);
      api(route() + "/analysis/attachment", { method: "DELETE" }).catch(
        (error) => notice(error.message),
      );
    }
  });
  $("analysis-method").addEventListener("change", () => {
    comparison = false;
    methods(true);
    if (state.detail?.workflow === "analysis.v2")
      renderTask(state.detail, state.epoch).catch((error) =>
        notice(error.message),
      );
  });
  $("analysis-kind").addEventListener("change", () => {
    populateMethods($("analysis-kind").value);
    comparison = false;
    methods(true);
  });
  $("analysis-compare").addEventListener("click", () => {
    comparison = true;
    methods(true);
  });
  $("remove-compare").addEventListener("click", () => {
    comparison = false;
    methods(true);
  });
  const drop = $("assistant");
  let depth = 0;
  drop.addEventListener("dragenter", (event) => {
    event.preventDefault();
    depth++;
    drop.classList.add("drag-over");
  });
  drop.addEventListener("dragover", (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  });
  drop.addEventListener("dragleave", () => {
    if (--depth <= 0) {
      depth = 0;
      drop.classList.remove("drag-over");
    }
  });
  drop.addEventListener("drop", (event) => {
    event.preventDefault();
    depth = 0;
    drop.classList.remove("drag-over");
    if (state.sending || uploading) return;
    const demoId = event.dataTransfer.getData("application/x-movielens-demo");
    if (demoId) {
      attachDemo(demoId);
      return;
    }
    const ref = event.dataTransfer.getData("application/x-movielens-cleaned");
    if (ref) {
      try {
        attach(JSON.parse(ref), "MovieLens 清洗数据");
      } catch {
        notice("无法识别这份清洗数据。");
      }
    } else if (event.dataTransfer.files.length === 1)
      upload(event.dataTransfer.files[0]);
    else notice("请一次拖入一个清洗数据 ZIP。");
  });
  window.analysisWorkbench = {
    example: fillExample,
    acceptMessages,
    attached: () => !!attachment || !!dataFailure,
    blocked: () => !!dataFailure,
    renderFailure,
    openSession,
    send,
    decorate,
    renderTask,
    refreshSources,
  };
})();
