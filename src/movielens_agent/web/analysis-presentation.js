"use strict";
// Draws one published analysis: the answer first, then how the two methods compare, then the fine print.
(() => {
  const names = { decision_tree: "决策树", svm: "SVM", kmeans: "K-Means", dbscan: "DBSCAN", pca: "PCA", svd: "截断 SVD" };
  const figure = (value, digits = 3) => (Number.isFinite(value) ? value.toLocaleString("zh-CN", { maximumFractionDigits: digits }) : "—");
  const percent = (value) => (Number.isFinite(value) ? (value * 100).toFixed(1) + "%" : "—");
  // Fixed order, checked for colour-blind separation; users outside every group stay grey.
  const colors = ["#007c9e", "#c94c12", "#5b5fc7", "#a87c00", "#b5427f", "#3c8f3c", "#8a63d2"], noiseColor = "#a3b1b5";
  const colorOf = (group) => (group < 0 ? noiseColor : colors[group % colors.length]);
  const groupName = words.group;
  const parameterNames = {
    max_depth: "最大深度", min_samples_leaf: "每片叶子最少样本", C: "惩罚强度", n_clusters: "分成几群", n_init: "重复尝试次数",
    eps: "邻域半径", min_samples: "成群最少邻居", n_components: "压缩到几维",
  };
  function section(title, ...children) {
    const box = node("section");
    if (title) box.append(node("h3", title));
    box.append(...children.filter(Boolean));
    return box;
  }
  function fold(title, ...children) {
    const box = node("details");
    box.append(node("summary", title), ...children.filter(Boolean));
    return box;
  }
  function table(headings, rows) {
    const wrap = node("div", undefined, "table-scroll"), result = node("table"), head = node("thead"), tr = node("tr"), body = node("tbody");
    const wordy = headings.map((_, column) => rows.some((row) => /[一-鿿]/.test(String(row[column] ?? ""))));
    headings.forEach((text, column) => tr.append(node("th", text, wordy[column] ? "text" : undefined)));
    for (const row of rows) {
      const line = node("tr");
      row.forEach((value, column) => line.append(node("td", String(value ?? "—"), wordy[column] ? "text" : undefined)));
      body.append(line);
    }
    head.append(tr); result.append(head, body); wrap.append(result); wrap.tabIndex = 0;
    return wrap;
  }
  function properties(values) {
    const list = node("dl", undefined, "result-properties");
    for (const [key, value] of Object.entries(values)) if (value !== undefined && value !== "—") list.append(node("dt", key), node("dd", String(value)));
    return list;
  }
  const parameters = (value) => Object.fromEntries(Object.entries(value || {}).filter(([key, v]) => parameterNames[key] && v !== null).map(([key, v]) => [parameterNames[key], typeof v === "number" ? figure(v) : v]));
  function cost(item) {
    const seconds = (value) => (Number.isFinite(value) ? (value < 0.01 ? "不到 0.01 秒" : figure(value, 2) + " 秒") : "—");
    return { "训练用时": seconds(item?.fit_seconds), "测试用时": seconds(item?.test_seconds), "输入大小": item?.input_array_bytes ? fileSize(item.input_array_bytes) : "—", "输出大小": item?.output_array_bytes ? fileSize(item.output_array_bytes) : "—", "模型大小": item?.model_file_bytes ? fileSize(item.model_file_bytes) : "—" };
  }
  // One row per measure, one column per method, so two methods can be read across.
  function measures(entries, rows) {
    return table(["", ...entries.map(([algorithm]) => names[algorithm])], rows.map(([label, get]) => [label, ...entries.map(([, item]) => get(item))]));
  }
  const missing = (records) => {
    const seen = new Map();
    for (const record of records) for (const item of record.value.unavailable || []) seen.set(item.user_id, item.status);
    return [...seen].map(([user, status]) => node("p", "用户 " + user + (status === "history_insufficient" ? " 训练期的评分太少，给不出结果。" : " 不在数据里。"), "notice"));
  };

  function predict({ report, selected, records }) {
    const entries = selected.map((algorithm) => [algorithm, report.classification[algorithm]]);
    const out = [...missing(records)], questions = new Map();
    for (const { value } of records) if ("prediction" in value) {
      const key = value.user_id + "/" + value.movie_id;
      questions.set(key, [...(questions.get(key) || []), value]);
    }
    for (const answers of questions.values()) {
      const box = node("div", undefined, "verdicts"), first = answers[0];
      for (const value of answers) {
        const card = node("div", undefined, "verdict");
        card.dataset.liked = String(!!value.prediction); card.dataset.algorithm = value.algorithm;
        card.append(
          node("span", names[value.algorithm] + (/[A-Z]$/.test(names[value.algorithm]) ? " " : "") + "认为"),
          node("strong", value.prediction ? "会打高分" : "不会打高分"),
          node("span", value.score_kind === "decision_score" ? "决策分数 " + (value.score >= 0 ? "+" : "−") + figure(Math.abs(value.score)) + "，大于 0 偏向高分" : "打高分的概率 " + percent(value.score)),
        );
        box.append(card);
      }
      out.push(section("用户 " + first.user_id + " 看了" + words.film(first.movie_id) + "，会打 4 分以上吗？", box,
        first.history_insufficient && node("p", "这位用户训练期的评分太少，预测不太可靠。", "notice"),
        node("p", "参考了这位用户之前的 " + number(first.training_events) + " 条评分。概率没有校准过，决策分数也不是概率，只适合看倾向。", "note")));
    }
    if (!questions.size && !records.length) out.push(node("p", "模型已经训练好。想知道某位用户会不会喜欢某部电影，直接在对话里问。", "note"));
    if (!entries.length) return out;
    const of = (get) => (item) => (item.test?.status === "not_evaluable" || !item.test ? "—" : percent(get(item.test)));
    out.push(section("猜得准不准", measures(entries, [
      ["猜对的比例", of((m) => m.accuracy)], ["说会打高分时，真的打了", of((m) => m.precision)], ["打了高分的，被猜中", of((m) => m.recall)],
      ["综合得分 F1", of((m) => m.f1)], ["区分能力 AUC", of((m) => m.roc_auc)],
    ]), node("p", "用训练时没见过的 " + number(entries[0][1].test?.rows) + " 条评分测的。", "note")));
    out.push(fold("验证集上的成绩", measures(entries, [
      ["猜对的比例", (item) => percent(item.validation?.accuracy)], ["综合得分 F1", (item) => percent(item.validation?.f1)], ["区分能力 AUC", (item) => percent(item.validation?.roc_auc)],
    ])));
    return out;
  }

  function groupList(item) {
    const list = node("div", undefined, "groups"), most = Math.max(...item.groups.map((group) => group.users));
    for (const group of item.groups) {
      const row = node("div", undefined, "group"), bar = node("i"), text = node("p");
      bar.style.width = (group.users / most) * 100 + "%"; bar.style.background = colorOf(group.noise ? -1 : group.cluster);
      text.append("爱看", node("strong", group.top_genres.map((v) => words.genre(v.genre)).join("、")), "，平均看过 " + figure(group.mean_history, 0) + " 部");
      row.append(node("h4", groupName(group.noise ? -1 : group.cluster)), node("span", number(group.users) + " 人"), bar, text);
      if (group.representative_movies?.length) row.append(node("p", "这几类里最热门的：" + group.representative_movies.map((movie) => movie.title).join("，"), "note"));
      list.append(row);
    }
    return list;
  }
  const clusterRows = [
    ["分成几群", (item) => figure(item.metrics.clusters)], ["没归进群的人", (item) => percent(item.metrics.noise_fraction)],
    ["轮廓系数（越大越好）", (item) => figure(item.metrics.silhouette)], ["DB 指数（越小越好）", (item) => figure(item.metrics.davies_bouldin)],
    ["CH 指数（越大越好）", (item) => figure(item.metrics.calinski_harabasz, 1)],
  ];
  function taste(item, features) {
    const rows = new Map();
    features.forEach((feature, index) => {
      const [kind, genre] = feature.split(":");
      if (!genre) return;
      const row = rows.get(genre) || {}; row[kind === "genre_fraction" ? "share" : "mean"] = item.profile[index]; rows.set(genre, row);
    });
    const shown = [...rows].filter(([, row]) => row.share > 0).sort((a, b) => b[1].share - a[1].share);
    return fold("用户 " + item.user_id + " 的口味", table(["类型", "看过的占比", "平均打分"], shown.map(([genre, row]) => [words.genre(genre), percent(row.share), figure(row.mean, 1)])),
      node("p", "来自训练期的 " + number(item.training_events) + " 条评分。一部电影可能属于几个类型，占比加起来会超过 100%。", "note"));
  }
  function cluster({ report, selected, records }) {
    const entries = selected.map((algorithm) => [algorithm, report.clustering[algorithm]]), out = [...missing(records)], users = new Map(), profiles = new Map();
    for (const { value } of records) for (const item of value.items || []) {
      users.set(item.user_id, { ...users.get(item.user_id), [value.algorithm]: item });
      if (item.profile && value.profiles) profiles.set(item.user_id, taste(item, value.profiles.features));
    }
    if (users.size) out.push(section("问到的用户在哪一群", table(["用户", ...selected.map((algorithm) => names[algorithm])],
      [...users].map(([user, found]) => [user, ...selected.map((algorithm) => (found[algorithm] ? groupName(found[algorithm].noise ? -1 : found[algorithm].cluster) : "—"))])), ...profiles.values()));
    for (const [algorithm, item] of entries) out.push(section(names[algorithm] + " 分出的 " + item.metrics.clusters + " 群", groupList(item)));
    if (entries.length) out.push(section("分得好不好", measures(entries, clusterRows), node("p", "没归进群的人不参与后三项打分。指标只说明数学上分得开不开，不能证明真有这样的人群。", "note")));
    return out;
  }

  function reduce({ report, selected, records, plots }) {
    const out = [...missing(records)], entries = selected.map((algorithm) => [algorithm, records.find((r) => r.value.algorithm === algorithm)?.value.evaluation || report.reduction[algorithm]]);
    if (!entries.length) return out;
    const first = entries[0][1], lead = node("div", undefined, "kept");
    const line = node("p"); line.append(node("strong", first.original_dimensions + " → " + first.dimensions, "figure"), node("span", "每位用户从 " + first.original_dimensions + " 个特征压到 " + first.dimensions + " 个"));
    lead.append(line); out.push(lead);
    for (const [algorithm] of entries) { const holder = node("section", undefined, "plot-holder"); plots.set(algorithm, holder); out.push(holder); }
    out.push(section("压缩之后还剩多少", measures(entries, [
      ["保留的差异", (item) => percent(item.information_retained)], ["还原误差（越小越好）", (item) => figure(item.reconstruction_mse)],
    ]), node("p", "“差异”指用户之间特征的变化幅度，不等于业务信息。", "note")));
    const rows = [];
    for (const [algorithm, item] of entries) for (const [method, after] of Object.entries(item.clustering || {})) {
      const before = report.clustering[method];
      if (before && !rows.length) rows.push(["压缩前", figure(before.metrics.clusters), percent(before.metrics.noise_fraction), figure(before.metrics.silhouette), "—"]);
      rows.push([names[algorithm] + " 压缩后", figure(after.metrics.clusters), percent(after.metrics.noise_fraction), figure(after.metrics.silhouette), figure(after.adjusted_rand_vs_original)]);
    }
    if (rows.length) out.push(section("压缩后分群变了吗", table(["", "群数", "没归进群", "轮廓系数", "和原来一致的程度"], rows), node("p", "一致程度最高是 1，越接近 0 说明分群变化越大。", "note")));
    return out;
  }

  function sections(view) {
    const { shown, report, selected, records, kind } = view, people = shown.some((k) => k !== "predict"), predicting = shown.includes("predict"), limits = node("ul");
    for (const text of report.limitations || []) {
      if ((!predicting && /决策树|SVM|预测对象|分类参数/.test(text)) || (!people && /PCA|降维|DBSCAN|聚类/.test(text))) continue;
      limits.append(node("li", words.plain(text)));
    }
    const day = (stamp) => utc(stamp).slice(0, 10);
    const settings = selected.flatMap((algorithm) => {
      const record = records.find((r) => r.value.algorithm === algorithm)?.value, item = report.classification[algorithm] || report.clustering[algorithm] || report.reduction[algorithm] || {};
      return [node("h4", names[algorithm]), properties({ ...parameters(record?.parameters || item.parameters), ...cost({ ...item, ...record?.resource_usage }) })];
    });
    return [
      ...shown.flatMap((k) => ({ predict, cluster, reduce })[k]({ ...view, selected: selected.filter((a) => kind(a) === k), records: records.filter((r) => kind(r.value.algorithm) === k) })),
      fold("用了哪些数据", node("p", "训练集 " + number(report.splits.train) + " 条（到 " + day(report.time_boundaries.train_end) + "），验证集 " + number(report.splits.validation) + " 条（到 " + day(report.time_boundaries.validation_end) + "），测试集 " + number(report.splits.test) + " 条。"),
        people && node("p", "只算训练期评分满 " + report.profiles.min_history + " 条的用户，共 " + number(report.profiles.eligible_users) + " 人；另有 " + number(report.profiles.excluded_users) + " 人评分太少，没有算进来。")),
      settings.length ? fold("参数和用时", ...settings) : null,
      limits.children.length ? fold("这些结果说明不了的", limits) : null,
    ].filter(Boolean);
  }

  function scatter(items, algorithm, mode) {
    const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
    const shape = (tag, attrs, text) => {
      const e = document.createElementNS(ns, tag);
      Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
      if (text !== undefined) e.textContent = text;
      svg.append(e); return e;
    };
    svg.setAttribute("viewBox", "0 0 640 400"); svg.setAttribute("class", "scatter"); svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", names[algorithm] + "压缩后的分布图，" + number(items.length) + " 位用户，每个点一位");
    const xs = items.map((i) => i.coordinates[0]), ys = items.map((i) => i.coordinates[1]);
    const x0 = Math.min(...xs), y0 = Math.min(...ys), dx = Math.max(Math.max(...xs) - x0, 1e-9), dy = Math.max(Math.max(...ys) - y0, 1e-9);
    const left = 46, right = 630, top = 12, bottom = 350;
    for (let i = 0; i <= 4; i++) {
      const x = left + (i / 4) * (right - left), y = bottom - (i / 4) * (bottom - top);
      shape("path", { d: `M${x} ${top}V${bottom}M${left} ${y}H${right}`, class: "plot-grid" });
      shape("text", { x, y: bottom + 20, "text-anchor": i === 4 ? "end" : "middle", class: "plot-tick" }, (x0 + (i / 4) * dx).toFixed(1));
      shape("text", { x: left - 8, y: y + 5, "text-anchor": "end", class: "plot-tick" }, (y0 + (i / 4) * dy).toFixed(1));
    }
    shape("text", { x: (left + right) / 2, y: 392, "text-anchor": "middle", class: "plot-tick" }, "横向是第 1 个新特征，纵向是第 2 个");
    for (const tick of svg.querySelectorAll("text")) if (tick.textContent === "-0.0") tick.textContent = "0.0";
    const many = items.length > 1000;
    for (const item of items) {
      const group = Object.values(mode === "original" ? item.original_clusters : item.reduced_clusters)[0];
      const dot = shape("circle", { cx: left + ((item.coordinates[0] - x0) / dx) * (right - left), cy: bottom - ((item.coordinates[1] - y0) / dy) * (bottom - top), r: many ? 2.4 : 4.5, fill: colorOf(group), opacity: many ? 0.5 : 0.85 });
      const title = document.createElementNS(ns, "title");
      title.textContent = "用户 " + item.user_id + "，压缩前" + groupName(Object.values(item.original_clusters)[0]) + "，压缩后" + groupName(Object.values(item.reduced_clusters)[0]);
      dot.append(title);
    }
    return svg;
  }
  function plotPanel(data, evaluation) {
    const box = node("figure", undefined, "plot"), heading = node("div", undefined, "section-heading"), switcher = node("div", undefined, "segments"), chart = node("div"), legend = node("div", undefined, "legend");
    switcher.setAttribute("role", "group"); switcher.setAttribute("aria-label", "按什么上色");
    function paint(mode) {
      for (const button of switcher.children) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
      chart.replaceChildren(data.items.length ? scatter(data.items, data.algorithm, mode) : node("p", "没有可以画的用户。", "note"));
      const counts = new Map();
      for (const item of data.items) { const group = Object.values(mode === "original" ? item.original_clusters : item.reduced_clusters)[0]; counts.set(group, (counts.get(group) || 0) + 1); }
      legend.replaceChildren(...[...counts].sort((a, b) => a[0] - b[0]).map(([group, count]) => {
        const entry = node("span"), dot = node("i"); dot.style.background = colorOf(group);
        entry.append(dot, groupName(group) + " · " + number(count) + " 人"); return entry;
      }));
    }
    for (const [mode, text] of [["original", "压缩前的群"], ["reduced", "压缩后的群"]]) {
      const button = node("button", text); button.type = "button"; button.dataset.mode = mode; button.addEventListener("click", () => paint(mode)); switcher.append(button);
    }
    heading.append(node("h3", names[data.algorithm] + "，保留 " + percent(evaluation.information_retained)), switcher);
    box.append(heading, chart, legend, lookup(data.items)); paint("original");
    return box;
  }
  function lookup(items) {
    const input = node("input"), result = node("p", undefined, "note"), label = node("label", "找一位用户", "field lookup");
    input.type = "search"; input.inputMode = "numeric"; input.placeholder = "输入用户编号"; label.append(input);
    input.addEventListener("input", () => {
      const wanted = input.value.trim(), item = items.find((v) => String(v.user_id) === wanted);
      result.textContent = !wanted ? "" : item ? "坐标 " + item.coordinates.map((v) => figure(v)).join("，") + "；压缩前" + groupName(Object.values(item.original_clusters)[0]) + "，压缩后" + groupName(Object.values(item.reduced_clusters)[0]) + "。" : "图里没有这位用户。";
    });
    return fold("查某位用户的坐标", label, result);
  }
  window.analysisPresentation = { sections, plotPanel };
})();
