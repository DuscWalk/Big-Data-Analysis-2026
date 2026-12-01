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
  const number = (value) =>
    Number.isFinite(value)
      ? value.toLocaleString("zh-CN", { maximumFractionDigits: 6 })
      : "不适用";
  const percent = (value) =>
    Number.isFinite(value) ? (value * 100).toFixed(2) + "%" : "不适用";
  const size = (value) =>
    Number.isFinite(value)
      ? value >= 1048576
        ? (value / 1048576).toFixed(2) + " MiB"
        : value >= 1024
          ? (value / 1024).toFixed(2) + " KiB"
          : value + " B"
      : "未记录";
  let sequence = 0;
  function table(headings, rows) {
    const wrap = node("div", undefined, "table-scroll"),
      result = node("table"),
      thead = node("thead"),
      tr = node("tr"),
      body = node("tbody");
    headings.forEach((text) => tr.append(node("th", text)));
    thead.append(tr);
    result.append(thead, body);
    rows.forEach((row) => {
      const item = node("tr");
      row.forEach((value) =>
        item.append(node("td", String(value ?? "不适用"))),
      );
      body.append(item);
    });
    wrap.append(result);
    return wrap;
  }
  function disclosure(label, content, open = false) {
    const details = node("details");
    details.append(node("summary", label), content);
    details.open = open;
    return details;
  }
  function properties(values) {
    const list = node("dl", undefined, "result-properties");
    for (const [key, value] of Object.entries(values || {})) {
      list.append(
        node("dt", key),
        node(
          "dd",
          value === null
            ? "null"
            : typeof value === "object"
              ? JSON.stringify(value)
              : String(value),
        ),
      );
    }
    return list;
  }
  function version(ref) {
    const box = node("div", undefined, "result-version");
    if (ref) box.append(node("p", ref.artifact_id), node("code", ref.version));
    return box;
  }
  function provenance(value) {
    const box = node("div");
    box.append(
      node("h4", "模型 / 结果版本"),
      version(value.model_ref),
      node("h4", "实际算法参数"),
      properties(value.parameters || value.evaluation?.parameters),
    );
    if (value.dataset_ref)
      box.append(node("h4", "输入数据版本"), version(value.dataset_ref));
    return disclosure("模型版本与实际参数", box);
  }
  function classificationMetrics(item) {
    return table(
      ["分区", "样本数", "F1", "准确率", "精确率", "召回率", "ROC AUC"],
      [
        ["验证集", item.validation],
        ["测试集", item.test],
      ]
        .filter(([, v]) => v)
        .map(([name, v]) => [
          name,
          v.rows,
          number(v.f1),
          number(v.accuracy),
          number(v.precision),
          number(v.recall),
          number(v.roc_auc),
        ]),
    );
  }
  function clusterMetrics(item) {
    const m = item.metrics;
    const box = node("div");
    box.append(
      table(
        ["群体数", "噪声比例", "轮廓系数", "DB 指数", "CH 指数"],
        [
          [
            m.clusters,
            percent(m.noise_fraction),
            number(m.silhouette),
            number(m.davies_bouldin),
            number(m.calinski_harabasz),
          ],
        ],
      ),
    );
    box.append(
      node(
        "p",
        "评价覆盖 " + m.rows + " 名训练期用户；质量指标仅计算非噪声点。",
        "field-help",
      ),
    );
    if (m.clusters < 2)
      box.append(
        node("p", "非噪声群体不足两个，相关簇质量指标不适用。", "field-help"),
      );
    return box;
  }
  function groupSummary(groups) {
    const box = node("div");
    box.append(
      table(
        ["群体", "人数", "主要观影类型", "平均历史量"],
        groups.map((g) => [
          g.noise ? "噪声（-1）" : "群体 " + g.cluster,
          g.users,
          g.top_genres.map((x) => x.genre).join("、"),
          number(g.mean_history),
        ]),
      ),
    );
    for (const g of groups) {
      const section = node("div", undefined, "group-interpretation");
      section.append(
        node("h4", g.noise ? "噪声点" : "群体 " + g.cluster),
        node("p", g.interpretation),
        node(
          "p",
          "代表性电影（训练期热门内容）：" +
            (g.representative_movies || [])
              .map((m) => m.title + " · MovieID " + m.movie_id)
              .join("；"),
        ),
      );
      box.append(section);
    }
    return box;
  }
  function profiles(value) {
    const box = node("div"),
      features = value.profiles.features;
    box.append(
      node(
        "p",
        "画像仅使用训练期记录；至少需要 " +
          value.profiles.min_history +
          " 条历史。未出现的类型均值使用先验 3，不表示实际评分。",
        "field-help",
      ),
    );
    for (const item of value.items) {
      const rows = features.map((name, i) => {
        const [kind, genre] = name.split(":");
        const label =
          kind === "genre_fraction"
            ? genre + " · 观影占比"
            : kind === "genre_mean"
              ? genre + " · 平均评分"
              : kind === "log_activity"
                ? "活跃度 log(1+评分数)"
                : "平均评分";
        return [
          label,
          name,
          kind === "genre_fraction"
            ? percent(item.profile[i])
            : number(item.profile[i]),
        ];
      });
      box.append(
        disclosure(
          "UserID " +
            item.user_id +
            " · " +
            item.training_events +
            " 条训练历史",
          table(["画像含义", "特征", "实际值"], rows),
        ),
      );
    }
    return disclosure("查看用户画像样例", box);
  }
  function experiment(report, selected, records) {
    const entries = selected
      .map((algorithm) => {
        const record = records.find((r) => r.value.algorithm === algorithm);
        return {
          algorithm,
          value:
            record?.value.evaluation ||
            report.classification[algorithm] ||
            report.clustering[algorithm] ||
            report.reduction[algorithm],
          ref: record?.value.model_ref,
        };
      })
      .filter((v) => v.value);
    const box = node("section", undefined, "experiment-comparison");
    if (entries.length !== 2) return box;
    const algorithms = entries.map((e) => e.algorithm);
    // Compare only two algorithms for the same task, using the published metrics.
    if (
      !algorithms.every((a) => ["decision_tree", "svm"].includes(a)) &&
      !algorithms.every((a) => ["kmeans", "dbscan"].includes(a)) &&
      !algorithms.every((a) => ["pca", "svd"].includes(a))
    )
      return box;
    const metrics = algorithms.includes("decision_tree")
      ? [
          ["验证 F1", (v) => v.validation.f1],
          ["测试 F1", (v) => v.test.f1],
          ["测试准确率", (v) => v.test.accuracy],
          ["测试 ROC AUC", (v) => v.test.roc_auc],
        ]
      : algorithms.includes("kmeans")
        ? [
            ["群体数", (v) => v.metrics.clusters],
            ["噪声比例", (v) => v.metrics.noise_fraction],
            ["轮廓系数", (v) => v.metrics.silhouette],
            ["DB 指数", (v) => v.metrics.davies_bouldin],
            ["CH 指数", (v) => v.metrics.calinski_harabasz],
          ]
        : [
            ["实际维数", (v) => v.dimensions],
            ["解释方差保留", (v) => v.information_retained],
            ["重构 MSE", (v) => v.reconstruction_mse],
            ["拟合秒数", (v) => v.fit_seconds],
            ["输出数组字节数", (v) => v.output_array_bytes],
          ];
    box.append(
      node("h3", "两种算法实验对照"),
      table(
        ["指标", names[algorithms[0]], names[algorithms[1]], "差值（右 − 左）"],
        metrics.map(([label, get]) => {
          const a = get(entries[0].value),
            b = get(entries[1].value);
          return [
            label,
            number(a),
            number(b),
            Number.isFinite(a) && Number.isFinite(b) ? number(b - a) : "不适用",
          ];
        }),
      ),
      node(
        "p",
        "比例指标以 0–1 表示；差值来自本次实际指标，不代表差异具有统计显著性。不同预处理和噪声覆盖范围应结合参数与群体规模解释。",
        "field-help",
      ),
    );
    return box;
  }
  function evidence(report, selected, records, ref) {
    const box = node("section", undefined, "analysis-evidence");
    box.append(
      node("h3", "结果依据与适用范围"),
      node(
        "p",
        "按时间切分：训练 " +
          number(report.splits.train) +
          " 条，验证 " +
          number(report.splits.validation) +
          " 条，测试 " +
          number(report.splits.test) +
          " 条。T1=" +
          utc(report.time_boundaries.train_end) +
          "；T2=" +
          utc(report.time_boundaries.validation_end) +
          "。画像冻结于 T1。",
        "field-help",
      ),
    );
    if (selected.some((a) => ["kmeans", "dbscan", "pca", "svd"].includes(a)))
      box.append(
        node(
          "p",
          "训练期合格用户 " +
            number(report.profiles.eligible_users) +
            " 人，历史不足排除 " +
            number(report.profiles.excluded_users) +
            " 人；门槛 " +
            report.profiles.min_history +
            " 条。用户筛选只过滤展示，评价指标仍覆盖整个训练期合格用户集合。",
          "field-help",
        ),
      );
    const versions = node("div");
    versions.append(node("h4", "清洗数据版本"), version(report.dataset_ref));
    for (const algorithm of selected) {
      const record = records.find((r) => r.value.algorithm === algorithm);
      versions.append(
        node("h4", names[algorithm] + " 模型 / 结果版本"),
        version(record?.value.model_ref || ref),
      );
    }
    versions.append(
      node("h4", "软件版本"),
      properties(report.software),
      node("h4", "配置版本"),
      properties(report.config_refs),
    );
    box.append(disclosure("核对数据、模型与配置版本", versions));
    const limits = node("ul");
    for (const text of report.limitations || []) {
      if (
        /决策树|SVM|预测对象|分类参数/.test(text) &&
        !selected.some((a) => ["decision_tree", "svm"].includes(a))
      )
        continue;
      if (
        /PCA|降维|DBSCAN|聚类/.test(text) &&
        !selected.some((a) => ["kmeans", "dbscan", "pca", "svd"].includes(a))
      )
        continue;
      limits.append(node("li", text));
    }
    box.append(
      node("h4", "未验证内容与局限"),
      limits,
      node(
        "p",
        "可在右侧继续追问，例如解释某个用户的分群、比较某项指标，或询问上述局限。",
        "field-help",
      ),
    );
    return box;
  }
  function resultDownload(session, messageId) {
    const link = node("a", "下载本次查询结果（JSON）");
    link.href =
      "/api/v1/sessions/" +
      encodeURIComponent(session) +
      "/messages/" +
      encodeURIComponent(messageId) +
      "/analysis-results.json";
    link.download = "analysis-results.json";
    return link;
  }
  function resources(usage) {
    const values = {};
    if (Number.isFinite(usage?.fit_seconds))
      values["拟合用时"] = number(usage.fit_seconds) + " 秒";
    if (Number.isFinite(usage?.test_seconds))
      values["测试评价用时"] = number(usage.test_seconds) + " 秒";
    if (Number.isFinite(usage?.input_array_bytes))
      values["输入数组"] = size(usage.input_array_bytes);
    if (Number.isFinite(usage?.output_array_bytes))
      values["输出数组"] = size(usage.output_array_bytes);
    if (Number.isFinite(usage?.model_file_bytes))
      values["模型文件"] = size(usage.model_file_bytes);
    const box = node("div");
    box.append(
      properties(values),
      node(
        "p",
        "用时为本次实际测量；数组字节数不等于进程峰值内存。",
        "field-help",
      ),
    );
    return box;
  }
  function comparison(original, reduced) {
    const rows = [];
    for (const [algorithm, after] of Object.entries(reduced || {})) {
      const before = original?.[algorithm];
      for (const [label, item] of [
        ["原始画像", before],
        ["降维表示", after],
      ]) {
        if (!item) continue;
        const m = item.metrics;
        rows.push([
          names[algorithm],
          label,
          m.clusters,
          percent(m.noise_fraction),
          number(m.silhouette),
          number(m.davies_bouldin),
          number(m.calinski_harabasz),
          label === "降维表示"
            ? number(item.adjusted_rand_vs_original)
            : "基准",
        ]);
      }
    }
    const box = node("section", undefined, "clustering-comparison");
    box.append(
      node("h4", "降维前后聚类对照"),
      table(
        ["聚类算法", "表示", "群体数", "噪声", "轮廓系数", "DB", "CH", "ARI"],
        rows,
      ),
    );
    box.append(
      node(
        "p",
        "不同表示的距离空间不同，内部指标不直接证明算法优劣；ARI 衡量与原始分群的一致性。",
        "field-help",
      ),
    );
    const params = node("div");
    for (const [algorithm, item] of Object.entries(reduced || {}))
      params.append(
        node("h4", names[algorithm] + " 实际参数"),
        properties(item.parameters),
      );
    box.append(disclosure("对照聚类的实际参数", params));
    return box;
  }
  function coordinates(items) {
    const box = node("div"),
      controls = node("div", undefined, "coordinate-controls"),
      input = node("input"),
      status = node("span"),
      prev = node("button", "上一页", "secondary"),
      next = node("button", "下一页", "secondary"),
      view = node("div");
    input.type = "search";
    input.placeholder = "按 UserID 查坐标";
    input.setAttribute("aria-label", "按 UserID 查坐标");
    prev.type = next.type = "button";
    let page = 0;
    function render() {
      const selected = input.value.trim()
          ? items.filter((v) => String(v.user_id) === input.value.trim())
          : items,
        pages = Math.max(1, Math.ceil(selected.length / 25));
      page = Math.min(page, pages - 1);
      view.replaceChildren(
        table(
          ["UserID", "完整降维坐标", "原始群体", "降维后群体"],
          selected
            .slice(page * 25, page * 25 + 25)
            .map((item) => [
              item.user_id,
              "[" + item.coordinates.map(number).join(", ") + "]",
              Object.values(item.original_clusters).join(", "),
              Object.values(item.reduced_clusters).join(", "),
            ]),
        ),
      );
      if (!selected.length)
        view.append(node("p", "该用户不在本次可用结果集合中。", "field-help"));
      status.textContent =
        page + 1 + " / " + pages + " 页 · " + selected.length + " 名用户";
      prev.disabled = page === 0;
      next.disabled = page >= pages - 1;
    }
    input.addEventListener("input", () => {
      page = 0;
      render();
    });
    prev.addEventListener("click", () => {
      page--;
      render();
    });
    next.addEventListener("click", () => {
      page++;
      render();
    });
    controls.append(input, prev, next, status);
    box.append(controls, view);
    render();
    return disclosure(
      "降维坐标（" + items.length + " 名用户，包含全部分量）",
      box,
    );
  }
  function scatter(items, algorithm, mode = "original") {
    const ns = "http://www.w3.org/2000/svg",
      svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 640 380");
    svg.setAttribute("class", "agent-scatter");
    svg.setAttribute("role", "img");
    svg.setAttribute(
      "aria-label",
      names[algorithm] +
        " 二维分布，" +
        items.length +
        " 名用户，第1分量与第2分量",
    );
    const shape = (tag, attrs, text) => {
      const e = document.createElementNS(ns, tag);
      Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
      if (text !== undefined) e.textContent = text;
      svg.append(e);
      return e;
    };
    if (!items.length)
      return node("p", "本次查询没有可绘制的用户。", "field-help");
    const xs = items.map((i) => i.coordinates[0]),
      ys = items.map((i) => i.coordinates[1]),
      x0 = Math.min(...xs),
      x1 = Math.max(...xs),
      y0 = Math.min(...ys),
      y1 = Math.max(...ys),
      dx = Math.max(x1 - x0, 1e-9),
      dy = Math.max(y1 - y0, 1e-9),
      colors = [
        "#ad352c",
        "#2876a3",
        "#43836a",
        "#9870a5",
        "#bb8425",
        "#458e95",
        "#ba638c",
      ];
    for (let i = 0; i <= 4; i++) {
      const x = 58 + (i / 4) * 555,
        y = 322 - (i / 4) * 292;
      shape("path", {
        d: "M" + x + " 30V322 M58 " + y + "H613",
        stroke: "#deddd6",
        "stroke-width": 0.6,
        fill: "none",
      });
      shape(
        "text",
        { x, y: 343, "text-anchor": "middle", class: "plot-tick" },
        (x0 + (i / 4) * dx).toFixed(2),
      );
      shape(
        "text",
        { x: 50, y: y + 4, "text-anchor": "end", class: "plot-tick" },
        (y0 + (i / 4) * dy).toFixed(2),
      );
    }
    shape(
      "text",
      { x: 335, y: 369, "text-anchor": "middle", class: "plot-axis" },
      "第 1 分量",
    );
    shape(
      "text",
      {
        x: 16,
        y: 176,
        transform: "rotate(-90 16 176)",
        "text-anchor": "middle",
        class: "plot-axis",
      },
      "第 2 分量",
    );
    for (const item of items) {
      const group = Object.values(
          mode === "original" ? item.original_clusters : item.reduced_clusters,
        )[0],
        circle = shape("circle", {
          cx: 58 + ((item.coordinates[0] - x0) / dx) * 555,
          cy: 322 - ((item.coordinates[1] - y0) / dy) * 292,
          r: items.length > 1000 ? 2 : 4,
          fill: group < 0 ? "#91958c" : colors[group % colors.length],
          opacity: items.length > 1000 ? 0.48 : 0.85,
        });
      const title = document.createElementNS(ns, "title");
      title.textContent =
        "UserID " +
        item.user_id +
        " · 坐标 [" +
        item.coordinates.slice(0, 2).map(number).join(", ") +
        "] · 原始群体 " +
        Object.values(item.original_clusters)[0] +
        " · 降维后群体 " +
        Object.values(item.reduced_clusters)[0];
      circle.append(title);
    }
    return svg;
  }
  function plotPanel(data, evaluation) {
    const figure = node("figure", undefined, "analysis-plot"),
      heading = node("div", undefined, "plot-heading"),
      label = node("label"),
      select = node("select"),
      chart = node("div"),
      legend = node("div", undefined, "plot-legend"),
      id = "plot-color-" + ++sequence,
      colors = [
        "#ad352c",
        "#2876a3",
        "#43836a",
        "#9870a5",
        "#bb8425",
        "#458e95",
        "#ba638c",
      ];
    select.id = id;
    label.htmlFor = id;
    label.textContent = "颜色";
    select.append(
      new Option("原始画像的群体", "original"),
      new Option("降维后的群体", "reduced"),
    );
    heading.append(node("h3", names[data.algorithm]), label, select);
    figure.append(
      heading,
      node(
        "p",
        data.original_dimensions +
          " → " +
          data.dimensions +
          " 维 · 解释方差保留 " +
          percent(evaluation.information_retained),
        "field-help",
      ),
      chart,
      legend,
      node(
        "figcaption",
        data.items.length +
          " 名训练期用户，每点代表一人；悬停查看 UserID 和坐标。仅显示前两个分量。",
        "field-help",
      ),
    );
    function paint() {
      chart.replaceChildren(scatter(data.items, data.algorithm, select.value));
      legend.replaceChildren();
      const counts = new Map();
      for (const item of data.items) {
        const group = Object.values(
          select.value === "original"
            ? item.original_clusters
            : item.reduced_clusters,
        )[0];
        counts.set(group, (counts.get(group) || 0) + 1);
      }
      [...counts]
        .sort((a, b) => a[0] - b[0])
        .forEach(([group, count]) => {
          const entry = node("span", undefined, "plot-legend-item"),
            dot = document.createElementNS("http://www.w3.org/2000/svg", "svg"),
            circle = document.createElementNS(dot.namespaceURI, "circle");
          dot.setAttribute("viewBox", "0 0 10 10");
          circle.setAttribute("cx", 5);
          circle.setAttribute("cy", 5);
          circle.setAttribute("r", 4);
          circle.setAttribute(
            "fill",
            group < 0 ? "#91958c" : colors[group % colors.length],
          );
          dot.append(circle);
          entry.append(
            dot,
            node(
              "span",
              (group < 0 ? "噪声" : "群体 " + group) + " · " + count,
            ),
          );
          legend.append(entry);
        });
    }
    select.addEventListener("change", paint);
    paint();
    figure.append(coordinates(data.items));
    return figure;
  }
  function renderResult(value, showPlot = true) {
    const box = node("section", undefined, "algorithm-output");
    box.dataset.algorithm = value.algorithm;
    box.append(node("h3", "已调用 " + names[value.algorithm]));
    if (value.items?.length === 0 && value.unavailable?.length) {
      for (const item of value.unavailable)
        box.append(
          node(
            "p",
            "UserID " +
              item.user_id +
              "：" +
              (item.status === "history_insufficient"
                ? "训练期历史不足。"
                : "用户不存在。"),
            "data-error-message",
          ),
        );
      box.append(
        node("p", "未生成该用户的分析结果。", "field-help"),
        provenance(value),
      );
      return box;
    }
    if ("prediction" in value) {
      box.append(
        node(
          "p",
          "UserID " + value.user_id + " · MovieID " + value.movie_id,
          "field-help",
        ),
        node(
          "p",
          value.prediction
            ? "预测类别：高分（评分 ≥ 4）"
            : "预测类别：评分低于 4",
          "prediction-label",
        ),
        node(
          "p",
          value.score_kind === "decision_score"
            ? "决策分数：" +
                (value.score >= 0 ? "+" : "") +
                number(value.score) +
                "（不是概率）"
            : "正类概率：" + percent(value.score) + "（未经校准）",
        ),
      );
      if (value.history_insufficient)
        box.append(
          node(
            "p",
            "用户训练期历史不足，预测可靠性有限。",
            "data-error-message",
          ),
        );
      box.append(
        node("p", "适用限制：" + value.applicability, "field-help"),
        node(
          "p",
          "使用 " +
            value.training_events +
            " 条训练期历史；这是发生评分条件下的高分预测，未验证实际推荐效果。",
          "field-help",
        ),
      );
      box.append(
        node("h4", "评价指标"),
        classificationMetrics(value.evaluation),
      );
    } else if (value.algorithm === "pca" || value.algorithm === "svd") {
      const e = value.evaluation;
      box.append(
        node(
          "p",
          e.original_dimensions +
            " → " +
            e.dimensions +
            " 维，解释方差保留 " +
            percent(e.information_retained) +
            "，重构 MSE " +
            number(e.reconstruction_mse),
        ),
      );
      if (showPlot) box.append(scatter(value.items, value.algorithm));
      box.append(
        node(
          "p",
          "本次查询返回 " + value.items.length + " 名用户的完整坐标。",
          "field-help",
        ),
        coordinates(value.items),
        comparison(value.original_clustering, e.clustering),
        disclosure("资源开销", resources(value.resource_usage || e)),
      );
    } else {
      box.append(
        table(
          ["UserID", "群体归属", "噪声点"],
          value.items.map((v) => [
            v.user_id,
            v.noise ? "噪声（-1）" : "群体 " + v.cluster,
            v.noise ? "是" : "否",
          ]),
        ),
        node("h4", "群体摘要"),
        groupSummary(value.evaluation.groups),
        profiles(value),
        node("h4", "评价指标"),
        clusterMetrics(value.evaluation),
      );
    }
    for (const item of value.unavailable || [])
      box.append(
        node(
          "p",
          "UserID " +
            item.user_id +
            "：" +
            (item.status === "history_insufficient"
              ? "训练期历史不足，无法返回该用户的分析结果。"
              : "用户不存在，无法返回该用户的分析结果。"),
          "data-error-message",
        ),
      );
    box.append(provenance(value));
    return box;
  }
  function renderSummary(algorithm, item, report, ref) {
    const box = node("section", undefined, "algorithm-output");
    box.dataset.algorithm = algorithm;
    box.append(node("h3", names[algorithm]));
    if (report.classification[algorithm])
      box.append(
        node(
          "p",
          "模型评价；目标预测结果在输入 UserID 和 MovieID 后展示。",
          "field-help",
        ),
        classificationMetrics(item),
      );
    else if (report.clustering[algorithm])
      box.append(
        clusterMetrics(item),
        node("h4", "群体摘要"),
        groupSummary(item.groups),
      );
    else
      box.append(
        node(
          "p",
          item.original_dimensions +
            " → " +
            item.dimensions +
            " 维，解释方差保留 " +
            percent(item.information_retained) +
            "，重构 MSE " +
            number(item.reconstruction_mse),
        ),
        comparison(report.clustering, item.clustering),
        disclosure("资源开销", resources(item)),
      );
    box.append(
      provenance({
        model_ref: ref,
        dataset_ref: report.dataset_ref,
        parameters: item.parameters,
      }),
    );
    return box;
  }
  function explanation(text) {
    const box = node("div", undefined, "analysis-explanation");
    function inline(parent, value) {
      for (const part of value.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)) {
        if (part.startsWith("**") && part.endsWith("**"))
          parent.append(node("strong", part.slice(2, -2)));
        else if (part.startsWith("`") && part.endsWith("`"))
          parent.append(node("code", part.slice(1, -1)));
        else parent.append(document.createTextNode(part));
      }
    }
    for (const block of text.trim().split(/\n\s*\n/)) {
      if (
        block.split("\n").every((line) => /^\s*(?:[-*]|\d+\.)\s+/.test(line))
      ) {
        const list = node(/^\s*\d+\./.test(block) ? "ol" : "ul");
        for (const line of block.split("\n")) {
          const item = node("li");
          inline(item, line.replace(/^\s*(?:[-*]|\d+\.)\s+/, ""));
          list.append(item);
        }
        box.append(list);
      } else {
        const heading = block.match(/^#{1,4}\s+(.+)$/),
          p = node(heading ? "h4" : "p");
        inline(p, heading ? heading[1] : block);
        box.append(p);
      }
    }
    return box;
  }
  async function openReport(session, taskId) {
    const dialog = $("analysis-report-dialog"),
      body = $("analysis-report-body");
    body.replaceChildren(node("p", "正在读取已发布报告…"));
    if (!dialog.open) dialog.showModal();
    try {
      const { report: r, artifact_ref: ref } = await api(
        "/sessions/" +
          encodeURIComponent(session) +
          "/tasks/" +
          encodeURIComponent(taskId) +
          "/analysis",
      );
      body.replaceChildren(
        node(
          "p",
          "训练、验证和测试按时间分离；以下数值读取自本次已发布报告。",
          "field-help",
        ),
        node("h3", "数据与时间边界"),
        properties({
          训练评分: r.splits.train,
          验证评分: r.splits.validation,
          测试评分: r.splits.test,
          "训练截止 T1": utc(r.time_boundaries.train_end),
          "验证截止 T2": utc(r.time_boundaries.validation_end),
        }),
      );
      for (const [algorithm, item] of Object.entries(r.classification))
        body.append(
          node("h3", names[algorithm]),
          classificationMetrics(item),
          node("h4", "实际参数"),
          properties(item.parameters),
        );
      for (const [algorithm, item] of Object.entries(r.clustering))
        body.append(
          node("h3", names[algorithm] + " · 原始画像"),
          clusterMetrics(item),
          groupSummary(item.groups),
          node("h4", "实际参数"),
          properties(item.parameters),
        );
      for (const [algorithm, item] of Object.entries(r.reduction))
        body.append(
          node("h3", names[algorithm]),
          properties({
            原始维数: item.original_dimensions,
            实际维数: item.dimensions,
            解释方差保留: percent(item.information_retained),
            "重构 MSE": number(item.reconstruction_mse),
          }),
          comparison(r.clustering, item.clustering),
          node("h4", "实际参数"),
          properties(item.parameters),
          node("h4", "资源开销"),
          resources(item),
        );
      body.append(
        node("h3", "模型 / 结果版本"),
        version(ref),
        node("h3", "输入数据版本"),
        version(r.dataset_ref),
        node("h3", "局限与解释范围"),
      );
      const list = node("ul");
      for (const text of r.limitations) list.append(node("li", text));
      body.append(list);
    } catch (error) {
      body.replaceChildren(
        node("p", "报告暂不可读取：" + error.message, "data-error-message"),
      );
    }
  }
  window.analysisPresentation = {
    renderResult,
    renderSummary,
    explanation,
    plotPanel,
    comparison,
    resources,
    openReport,
    experiment,
    evidence,
    resultDownload,
  };
})();
