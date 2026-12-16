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
    "analysis.features": "整理训练期的观影记录",
    "analysis.classification": "训练并挑选参数",
    "analysis.test": "用测试集打分",
    "analysis.clustering": "给用户分群",
    "analysis.reduction": "压缩画像",
    "analysis.publish": "整理结果",
    "verify-source": "核对清洗数据",
    "build-features": "整理训练期的观影记录",
    "fit-and-evaluate": "训练并打分",
    "publish-analysis": "整理结果",
    published: "完成",
  };
  const posters = { classification: "predict", clustering: "cluster", reduction: "reduce" };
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
      new Option("两种都试，自动对比", ""),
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
          ? "请对比 " + chosen.algorithms.map((a) => names[a]).join(" 和 ")
          : "请用 " + names[chosen.algorithms[0]];
    const examples = {
      classification: "预测用户 670 会不会给《The American President》（电影 11）打高分，并说明结果。",
      clustering: "看看用户 670、671 属于哪一群，各自爱看什么。",
      reduction:
        "把用户画像降到 2 维，展示前 30 名用户的分布，并评价保留了多少信息。",
    };
    $("prompt").value = (prefix + "，" + examples[chosen.task_type]).replace(/([\u4e00-\u9fff]) (?=[\u4e00-\u9fff])/g, "$1");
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
    $("analysis-auto-note").textContent = automatic
      ? "会用" + taskAlgorithms[$("analysis-kind").value].map((a) => names[a]).join("和") + "各算一遍再对比"
      : "";
    $("analysis-compare").setAttribute("aria-pressed", String(comparison));
    $("prompt").placeholder = attachment
      ? {
          classification: "例如：用户 670 会不会喜欢《The American President》",
          clustering: "例如：用户 670、671 属于哪一群",
          reduction: "例如：降到 2 维，看看用户怎么分布",
        }[$("analysis-kind").value]
      : "问一个问题，或者点一张海报开始";
    document.querySelectorAll(".poster").forEach((poster) =>
      poster.setAttribute("aria-pressed", String(!!attachment && poster.dataset.kind === posters[$("analysis-kind").value])),
    );
    save();
    if (example) fillExample();
  }
  function setAttachment(value, persist = true) {
    const wasRejected = !!dataFailure;
    dataFailure = null;
    if (wasRejected) notice("");
    $("agent-attachment").classList.remove("invalid-data");
    attachment = value;
    $("agent-attachment").classList.toggle("hidden", !value);
    $("analysis-methods").classList.toggle("hidden", !value);
    $("agent-data-drop").classList.toggle("hidden", !!value);
    document
      .querySelector(".governance-selection")
      .classList.toggle("hidden", !!value);
    document.querySelector(".suggestions").classList.toggle("hidden", !!value);
    $("agent-data-drop").open = false;
    if (value) {
      $("attached-name").textContent = value.label || "清洗好的数据";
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
    if (persist) save();
  }
  function failData(error, label = "清洗数据") {
    setAttachment(null);
    dataFailure = { ...error, label };
    $("agent-attachment").classList.remove("hidden");
    $("agent-attachment").classList.add("invalid-data");
    $("attached-name").textContent = label;
    $("attached-count").textContent =
      error.code === "DATA_VERSION_MISMATCH"
        ? "几张表对不上，没法分析"
        : error.code === "DATA_MISSING"
          ? "缺了一部分，没法分析"
          : "这份数据用不了";
    document.querySelector(".governance-selection").classList.add("hidden");
    document.querySelector(".suggestions").classList.add("hidden");
    $("prompt").placeholder = "换一份完整的清洗数据再继续";
    renderFailure();
    $("send").disabled = true;
  }
  function renderFailure() {
    if (dataFailure) notice(dataFailure.message + "\n没有开始计算。移除这份数据，或换一份完整的再试。");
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
      notice("请选一个清洗好的 ZIP 文件。");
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
      setAttachment({ ...value, label: "上传的清洗数据" });
      await refreshSources(session);
      $("prompt").focus();
    } catch (error) {
      if (session === state.session) {
        failData(
          { code: error.code || "DATA_UNAVAILABLE", message: error.message },
          "上传的文件",
        );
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
    sending(true, "正在读取示例…");
    let file;
    try {
      const response = await fetch(
        "/api/v1/analysis/failure-demos/" +
          encodeURIComponent(demoId) +
          "/download",
      );
      if (!response.ok) throw new Error("示例暂时读不到，刷新后再试。");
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
    available = sources;
    const box = $("cleaned-data-list");
    const card = (title, text, use, drag) => {
      const button = node("button", undefined, "data-source");
      button.type = "button";
      button.draggable = true;
      button.append(node("strong", title), node("span", text));
      button.addEventListener("click", use);
      button.addEventListener("dragstart", (event) => {
        event.dataTransfer.setData(...drag);
        event.dataTransfer.effectAllowed = "copy";
      });
      return button;
    };
    box.replaceChildren(
      ...sources.map((source) =>
        card(
          sourceLabel(source),
          source.rows ? number(source.rows.ratings) + " 条评分，" + number(source.rows.users) + " 名用户，" + number(source.rows.movies) + " 部电影" : "可以直接拿来分析",
          () => attach(source.dataset_ref, sourceLabel(source)),
          ["application/x-movielens-cleaned", JSON.stringify(source.dataset_ref)],
        ),
      ),
      ...demoPage.items.map((demo) =>
        card(demo.label, words.plain(demo.description), () => attachDemo(demo.demo_id), ["application/x-movielens-demo", demo.demo_id]),
      ),
    );
    if (!sources.length) box.prepend(node("p", "还没有清洗好的数据。先清洗一次，或上传一份。", "note"));
  }
  let available = [];
  const sourceLabel = (source) => source.quality_evidence_kind === "archived_verification_summary" ? "云端清洗好的数据" : "清洗好的数据";
  // A poster was chosen: attach the newest cleaned data, pick the task and write an example question.
  async function start(task) {
    if (!task) {
      if (attachment || dataFailure) $("remove-data").click();
      return;
    }
    if (!attachment) {
      if (!available.length) {
        $("agent-data-drop").open = true;
        notice("这件事要用清洗好的数据。先点「清洗数据」跑一次，或在这里上传一份。");
        return;
      }
      await attach(available[0].dataset_ref, sourceLabel(available[0]));
      if (!attachment) return;
    }
    comparison = false;
    populateMethods(task);
    methods(true);
    $("prompt").focus();
  }
  async function openSession(session) {
    latestOutput = null;
    analysisMessages = [];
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
          ? "正在准备…"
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
    sending(true, "正在想…");
    notice("");
    echo(content);
    let settled = false;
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
              new Option("分析 · 进行中", taskId),
            );
          $("task-select").value = taskId;
        }
        await loadMessages();
        if (response.response_origin === "application_receipt" && taskId) {
          await waitTask(session, taskId);
          continue;
        }
        settled = true;
        clearSubmittedDraft(session, content);
        await refreshTasks(false);
        return;
      }
      if (session === state.session)
        throw new Error("这次没有得到结果，请再试一次。");
    } catch (error) {
      if (session === state.session) notice(error.message);
    } finally {
      if (!settled) restoreDraft(session, content);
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
        (meta.error ? [{ operation: "", error: meta.error }] : []);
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
    if (records.length || failures.length)
      latestOutput = {
        session,
        messageId: item.message_id,
        records,
        failures,
        taskIds,
        selection: meta.analysis_selection,
      };
    if (records.length && taskIds.length) container.append(resultCard(posters[algorithmTask[records[0].value.algorithm]], taskIds.at(-1)));
  }
  function acceptMessages(items, session) {
    if (session === state.session) analysisMessages = items;
  }
  function kindOf(task) {
    const asked = analysisMessages.findLast((item) => item.metadata?.analysis_selection && (item.task_id === task.task_id || item.metadata.task_ids?.includes(task.task_id)));
    return posters[asked?.metadata.analysis_selection.task_type || $("analysis-kind").value];
  }
  async function renderTask(task, epoch) {
    const render = ++resultGeneration,
      session = state.session;
    const current = () =>
      render === resultGeneration && epoch === state.epoch && session === state.session && task.task_id === state.task;
    const box = $("analysis-task-summary"),
      base = "/sessions/" + encodeURIComponent(session),
      titles = { predict: "正在预测", cluster: "正在分群", reduce: "正在降维" };
    if (task.status !== "succeeded") {
      const kind = kindOf(task), active = ["queued", "running"].includes(task.status);
      resultKind(kind, active ? titles[kind] : undefined);
      taskStatus(task.status, active ? phases[task.stage] || "马上开始" : "");
      const steps = node("ol", undefined, "attempts");
      for (const attempt of task.attempts || []) {
        const item = node("li");
        item.dataset.status = attempt.status;
        item.append(node("strong", phases[attempt.stage] || "其他处理"), node("span", attempt.status === "succeeded" ? duration(attempt.started_at, attempt.ended_at) : statuses[attempt.status] || ""));
        steps.append(item);
      }
      box.replaceChildren(
        ...(active ? [] : [node("p", words.plain(task.error) || "还不能确认有没有算完。刷新看看，先别重复提交。", "notice")]),
        ...(steps.children.length ? [steps] : [node("p", "在排队，马上开始。", "note")]),
      );
      return;
    }
    const value = await api(base + "/tasks/" + task.task_id + "/analysis");
    if (!current()) return;
    const report = value.report,
      presentation = window.analysisPresentation;
    const output =
      latestOutput?.session === session &&
      (latestOutput.taskIds.includes(task.task_id) || (!latestOutput.taskIds.length && latestOutput.failures.length))
        ? latestOutput
        : null;
    const records =
      output?.records.filter(
        (record) =>
          record.value.dataset_ref.artifact_id === report.dataset_ref.artifact_id &&
          record.value.dataset_ref.version === report.dataset_ref.version,
      ) || [];
    const failed = (algorithm) => (output?.failures || []).some((failure) => failure.operation.split(".")[1] === algorithm);
    const published = { ...report.classification, ...report.clustering, ...report.reduction };
    const selected = (
      records.length
        ? [...new Set(records.map((record) => record.value.algorithm))]
        : output?.failures.length
          ? []
          : output?.selection?.algorithms || report.configuration.algorithms || Object.keys(published)
    ).filter((algorithm) => published[algorithm] && (!failed(algorithm) || records.some((record) => record.value.algorithm === algorithm)));
    // One report can hold several kinds of analysis; draw the ones this question used.
    const shown = [...new Set(selected.map((algorithm) => posters[algorithmTask[algorithm]]))];
    resultKind(shown[0] || kindOf(task), shown.length > 1 ? "分析结果" : undefined);
    taskStatus(
      output?.failures.length ? "failed" : "succeeded",
      output?.failures.length ? (records.length ? "只得到一部分结果" : "这次没查到结果") : selected.length > 3 ? selected.length + " 种方法" : selected.map((algorithm) => names[algorithm]).join("、"),
    );
    const plots = new Map();
    box.replaceChildren(
      ...(output?.failures || []).map((failure) =>
        node("p", (names[failure.operation.split(".")[1]] ? names[failure.operation.split(".")[1]] + "：" : "") + words.plain(failure.error.message), "notice"),
      ),
      ...presentation.sections({ shown, report, selected, records, plots, kind: (algorithm) => posters[algorithmTask[algorithm]] }),
      downloads(task, session, output, records, selected),
    );
    if (!selected.length && !output?.failures.length) box.prepend(node("p", "这次没有可以展示的结果。", "note"));
    await Promise.all(
      [...plots].map(async ([algorithm, holder]) => {
        const record = records.find((r) => r.value.algorithm === algorithm),
          taskId = record?.arguments.task_id || task.task_id,
          evaluation = record?.value.evaluation || report.reduction[algorithm];
        holder.append(node("p", "正在画图…", "note"));
        try {
          let first = null,
            items = [],
            offset = 0;
          while (true) {
            const data = await api(base + "/tasks/" + taskId + "/analysis/visualization?algorithm=" + algorithm + "&offset=" + offset);
            if (!current()) return;
            first = first || data;
            items.push(...data.items);
            if (!data.has_more) break;
            offset += data.items.length;
          }
          holder.replaceChildren(presentation.plotPanel({ ...first, items }, evaluation));
        } catch (error) {
          if (current()) holder.replaceChildren(node("p", names[algorithm] + " 的图画不出来：" + words.plain(error.message), "notice"));
        }
      }),
    );
  }
  function downloads(task, session, output, records, selected) {
    const section = node("section"),
      list = node("div", undefined, "downloads"),
      base = "/api/v1/sessions/" + encodeURIComponent(session),
      report = base + "/tasks/" + encodeURIComponent(task.task_id) + "/analysis/report.html";
    const add = (title, detail, href, name) => {
      const link = node("a");
      link.append(node("strong", title), node("span", detail));
      link.href = href;
      if (name) link.download = name;
      else {
        link.target = "_blank";
        link.rel = "noopener";
      }
      list.append(link);
    };
    add("完整报告", "新窗口打开，可以打印", report);
    add("完整报告", "HTML", report + "?download=true", "分析报告.html");
    if (records.length) add("这次查询的结果", "JSON", base + "/messages/" + encodeURIComponent(output.messageId) + "/analysis-results.json", "查询结果.json");
    const titles = { "report.md": "文字报告", "report.json": "全部指标和参数", "users.jsonl": "每位用户的画像和分组", "pca.svg": "PCA 分布图", "svd.svg": "截断 SVD 分布图" };
    for (const artifact of task.artifacts || [])
      for (const file of artifact.files) {
        const algorithm = file.name.split(".")[0];
        if (!titles[file.name] || (names[algorithm] && !selected.includes(algorithm))) continue;
        const href = base + "/artifacts/" + encodeURIComponent(artifact.ref.artifact_id) + "/versions/" + encodeURIComponent(artifact.ref.version) + "/files/" + encodeURIComponent(file.name);
        add(titles[file.name], file.name.split(".").pop().toUpperCase() + " · " + fileSize(file.size_bytes), href, file.name);
      }
    section.append(node("h3", "下载"), list);
    return section;
  }
  $("upload-data").addEventListener("click", () => $("data-file").click());
  document.addEventListener("click", (event) => {
    if (!$("agent-data-drop").contains(event.target) && !event.target.closest(".poster")) $("agent-data-drop").open = false;
  });
  $("data-file").addEventListener("change", (event) => {
    if (event.target.files[0]) upload(event.target.files[0]);
  });
  $("remove-data").addEventListener("click", () => {
    if (!state.sending) {
      setAttachment(null);
      $("prompt").value = "";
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
  const drop = $("chat-form");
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
        attach(JSON.parse(ref), "清洗好的数据");
      } catch {
        notice("认不出这份数据。");
      }
    } else if (event.dataTransfer.files.length === 1)
      upload(event.dataTransfer.files[0]);
    else notice("一次只能放一个 ZIP 文件。");
  });
  window.analysisWorkbench = {
    start,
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
