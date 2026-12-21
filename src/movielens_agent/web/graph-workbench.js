"use strict";
(() => {
  const fmt = value => Number.isFinite(value) ? value.toFixed(4) : "不适用";
  const taskId = () => state.task;

  function metric(label, value, note) {
    const box = node("div", undefined, "graph-metric");
    box.append(node("span", label), node("strong", number(value)), node("small", note));
    return box;
  }

  function tool(title, controls, run) {
    const box = node("section", undefined, "graph-tool"), output = node("div", "等待查询", "graph-output field-help");
    box.append(node("h3", title), controls, output);
    controls.querySelector("button").addEventListener("click", async () => {
      output.textContent = "正在读取已发布图包…";
      try { await run(output); } catch (error) { output.textContent = error.message; }
    });
    return box;
  }

  function list(items, render) {
    const ordered = node("ol");
    items.forEach(item => ordered.append(node("li", render(item))));
    return ordered;
  }

  function svgElement(tag, attributes = {}) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attributes).forEach(([name, value]) => element.setAttribute(name, value));
    return element;
  }

  function renderSubgraph(value) {
    const svg = svgElement("svg", {viewBox: "0 0 680 360", class: "graph-subgraph", role: "img",
      "aria-label": `用户 ${value.user_id} 在社区 ${value.community} 中的局部相似邻域`});
    const users = value.nodes.filter(item => item.kind === "user");
    const positions = new Map([[`user:${value.user_id}`, {x: 72, y: 180}]]);
    users.filter(item => item.role === "neighbor").forEach((item, index, items) =>
      positions.set(item.id, {x: 440, y: 35 + index * 290 / Math.max(items.length - 1, 1)}));
    value.edges.forEach(edge => {
      const source = positions.get(edge.source), target = positions.get(edge.target);
      if (!source || !target) return;
      const line = svgElement("line", {x1: source.x, y1: source.y, x2: target.x, y2: target.y,
        class: "similarity"});
      const title = svgElement("title"); title.textContent = `训练期评分余弦相似度 ${edge.weight.toFixed(4)}`;
      line.append(title); svg.append(line);
    });
    value.nodes.forEach(item => {
      const position = positions.get(item.id); if (!position) return;
      const radius = item.role === "selected" ? 13 : 8;
      const circle = svgElement("circle", {cx: position.x, cy: position.y, r: radius,
        class: item.role === "selected" ? "selected-user" : "neighbor-user"});
      const title = svgElement("title"); title.textContent = item.label;
      circle.append(title); svg.append(circle);
      const label = svgElement("text", {x: position.x + 15, y: position.y + 4, class: "node-label"});
      label.textContent = item.label;
      svg.append(label);
    });
    const legend = node("div", undefined, "graph-legend");
    legend.append(node("span", "查询用户", "selected"), node("span", "同社区相似用户"));
    return [svg, legend];
  }

  function renderUserProfile(profile) {
    const box = node("section", undefined, "recommendation-profile");
    box.append(node("h4", "训练期用户画像"));
    const stats = node("div", undefined, "profile-stats");
    [["评分数", number(profile.training_ratings)], ["平均评分", profile.mean_rating.toFixed(2)],
      ["高分电影", number(profile.high_rating_movies)]].forEach(([label, value]) => {
      const item = node("div"); item.append(node("span", label), node("strong", value)); stats.append(item);
    });
    const genres = node("div", undefined, "genre-chips");
    profile.top_genres.forEach(item => genres.append(node("span", `${item.genre} · ${item.high_rating_movies}`)));
    const history = node("ul", undefined, "history-highlights");
    profile.history_highlights.forEach(item => history.append(node("li", `${item.rating.toFixed(0)} 分 · ${item.title} · ${item.genres.join(" / ")}`)));
    box.append(stats, node("h4", "高分类型偏好"), genres, node("h4", "代表性历史高分电影"), history);
    return box;
  }

  function renderRecommendationItem(item, algorithm) {
    const card = node("article", undefined, "recommendation-card");
    const heading = node("div", undefined, "recommendation-heading");
    heading.append(node("strong", item.title), node("span", `推荐分 ${item.score.toFixed(4)}`));
    const genres = node("p", item.genres.join(" / "), "field-help");
    const reason = node("p", item.reason, "recommendation-reason");
    if (item.matched_genres.length) reason.append(node("span", ` 类型联系：${item.matched_genres.join(" / ")}`));
    const details = node("details"), summary = node("summary", "查看分数贡献");
    const contributions = node("ol", undefined, "contribution-list");
    item.contributors.forEach(value => {
      const source = algorithm === "uucf" ? `用户 ${value.user_id}` : value.title;
      const relation = algorithm === "uucf" ? `用户相似度 ${value.similarity.toFixed(4)}` :
        `电影相似度 ${value.similarity.toFixed(4)}${value.matched_genres.length ? " · 共同类型 " + value.matched_genres.join(" / ") : ""}`;
      contributions.append(node("li", `${source} · ${relation} · 分数贡献 ${value.score_contribution.toFixed(4)}`));
    });
    details.append(summary, contributions); card.append(heading, genres, reason, details);
    return card;
  }

  const communityColors = ["#ad352c", "#286eaa", "#33875b", "#a3549b", "#cf6f25", "#6f6a32", "#3f7f82", "#815f42"];

  function renderCommunityOverview(value, title) {
    const card = node("article", undefined, "community-overview-card");
    const heading = node("div", undefined, "community-overview-heading");
    heading.append(node("h3", title), node("span", `${value.total_communities} 个社区 · 模块度 ${fmt(value.modularity)}`, "field-help"));
    const svg = svgElement("svg", {viewBox: "0 0 520 420", class: "community-overview-graph", role: "img",
      "aria-label": `${title} 的代表性用户相似网络`});
    const positions = new Map(), centerX = 260, centerY = 205, radius = 165;
    value.nodes.forEach((item, index, items) => {
      const angle = -Math.PI / 2 + index * Math.PI * 2 / items.length;
      positions.set(item.id, {x: centerX + Math.cos(angle) * radius, y: centerY + Math.sin(angle) * radius});
    });
    value.edges.forEach(edge => {
      const source = positions.get(edge.source), target = positions.get(edge.target); if (!source || !target) return;
      const line = svgElement("line", {x1: source.x, y1: source.y, x2: target.x, y2: target.y,
        class: edge.same_community ? "community-edge internal" : "community-edge external"});
      line.setAttribute("stroke-width", String(.4 + edge.weight * 1.8)); svg.append(line);
    });
    value.nodes.forEach(item => {
      const position = positions.get(item.id), colorIndex = value.displayed_communities.indexOf(item.community);
      const circle = svgElement("circle", {cx: position.x, cy: position.y, r: 7,
        fill: communityColors[Math.max(0, colorIndex) % communityColors.length]});
      const titleNode = svgElement("title"); titleNode.textContent = `用户 ${item.user_id} · 社区 ${item.community} · 加权度 ${item.weighted_degree.toFixed(3)}`;
      circle.append(titleNode); svg.append(circle);
      const label = svgElement("text", {x: position.x + (position.x < centerX ? -10 : 10), y: position.y + 3,
        "text-anchor": position.x < centerX ? "end" : "start"}); label.textContent = item.user_id; svg.append(label);
    });
    const legend = node("div", undefined, "community-color-legend");
    value.displayed_communities.forEach((community, index) => {
      const item = node("span", `社区 ${community}`); item.style.setProperty("--community-color", communityColors[index % communityColors.length]); legend.append(item);
    });
    const summaries = node("div", undefined, "community-summary-grid");
    value.summaries.slice(0, 4).forEach(item => {
      const summary = node("section", undefined, "community-summary-card");
      summary.append(node("strong", `社区 ${item.community} · ${number(item.users)} 人`),
        node("p", item.top_genres.map(value => value.genre).join(" / "), "field-help"),
        node("p", `内部边 ${number(item.internal_edges)} · 密度 ${item.density.toFixed(4)}`),
        node("p", item.representative_movies.map(value => value.title).join("；"), "representative-movies"));
      summaries.append(summary);
    });
    card.append(heading, svg, legend, node("p", value.sampling.rule, "field-help"), summaries);
    return card;
  }

  function renderCommunityComparison(modularity, agglomerative) {
    const section = node("section", undefined, "community-comparison");
    const heading = node("div", undefined, "section-heading");
    const text = node("div"); text.append(node("h4", "社区发现整体结果"), node("p", "同一训练用户投影 · 从完整结果抽取代表性节点与真实相似边；颜色表示社区")); heading.append(text);
    const grid = node("div", undefined, "community-comparison-grid");
    grid.append(renderCommunityOverview(modularity, "模块度优化社区"), renderCommunityOverview(agglomerative, "BIRCH 层次聚类"));
    section.append(heading, grid); return section;
  }

  async function query(operation, arguments_) {
    const result = await api(route() + "/graph/query", {method: "POST", body: JSON.stringify({operation, arguments: arguments_})});
    return result.data.value;
  }

  function recommendationTool() {
    const controls = node("div", undefined, "graph-controls");
    const algorithm = node("select"), user = node("input"), button = node("button", "查询推荐");
    algorithm.append(new Option("UUCF · 用户协同过滤", "uucf"), new Option("IICF · 物品协同过滤", "iicf"));
    user.type = "number"; user.min = "1"; user.value = "670"; user.setAttribute("aria-label", "用户 ID");
    controls.append(algorithm, user, button);
    return tool("个性化推荐", controls, async output => {
      const value = await query("recommendation." + algorithm.value, {task_id: taskId(), user_id: Number(user.value), limit: 10});
      output.replaceChildren(node("p", `${algorithm.value.toUpperCase()} · Precision@10 ${fmt(value.evaluation.precision_at_k)} · Recall@10 ${fmt(value.evaluation.recall_at_k)} · NDCG@10 ${fmt(value.evaluation.ndcg_at_k)}`, "field-help"));
      if (!value.items.length) { output.append(node("p", value.unavailable_reason)); return; }
      output.append(renderUserProfile(value.user_profile));
      const results = node("div", undefined, "recommendation-results");
      value.items.forEach(item => results.append(renderRecommendationItem(item, algorithm.value))); output.append(results);
    });
  }

  function communityTool(modularityOverview, agglomerativeOverview) {
    const controls = node("div", undefined, "graph-controls");
    const algorithm = node("select"), user = node("input"), button = node("button", "查询社区");
    algorithm.append(new Option("模块度优化", "modularity"), new Option("BIRCH 层次聚类", "agglomerative"));
    user.type = "number"; user.min = "1"; user.value = "670"; user.setAttribute("aria-label", "用户 ID");
    controls.append(algorithm, user, button);
    const box = node("section", undefined, "graph-tool"), output = node("div", "等待查询", "graph-output field-help");
    box.append(node("h3", "社区发现"),
      node("p", "整体图是社区发现的主要输出；下方查询用于查看某位用户被分到哪个社区，以及其同社区相似邻居。", "field-help"),
      renderCommunityComparison(modularityOverview, agglomerativeOverview),
      node("h4", "单用户社区归属与局部邻域", "community-query-title"), controls, output);
    button.addEventListener("click", async () => {
      output.textContent = "正在读取已发布图包…";
      try {
      const [value, subgraph] = await Promise.all([
        query("community." + algorithm.value, {task_id: taskId(), user_ids: [Number(user.value)]}),
        query("graph.subgraph", {task_id: taskId(), algorithm: algorithm.value, user_id: Number(user.value), limit: 8}),
      ]);
      const item = value.items[0];
      if (!item) { output.textContent = "用户不在当前图版本中"; return; }
      const caption = node("p", `用户 ${item.user_id} · 社区 ${item.community} · ${item.status === "completed" ? "训练历史合格" : "训练历史不足"}`);
      output.replaceChildren(caption);
      if (subgraph.status === "completed") output.append(...renderSubgraph(subgraph), node("p", subgraph.explanation, "field-help"));
      } catch (error) { output.textContent = error.message; }
    });
    return box;
  }

  function linkTool(genres) {
    const controls = node("div", undefined, "graph-controls");
    const algorithm = node("select"), genre = node("select"), button = node("button", "查询排名");
    algorithm.append(new Option("PageRank", "pagerank"), new Option("主题敏感 PageRank", "topic_pagerank"));
    genres.forEach(value => genre.append(new Option(value, value))); genre.value = "Sci-Fi"; genre.disabled = true;
    algorithm.addEventListener("change", () => { genre.disabled = algorithm.value === "pagerank"; });
    controls.append(algorithm, genre, button);
    return tool("电影链接分析", controls, async output => {
      const value = await query("link." + algorithm.value, {task_id: taskId(), genre: algorithm.value === "topic_pagerank" ? genre.value : null, limit: 10});
      output.replaceChildren(list(value.items, item => `${item.title} · ${item.score.toFixed(6)} · ${item.genres.join(" / ")}`));
    });
  }

  async function renderTask(task, epoch) {
    const root = $("graph-task-summary"); root.replaceChildren();
    if (task.status !== "succeeded") {
      root.append(node("h2", "迭代三 · 知识图谱构建结果"), node("p", task.status === "failed" ? task.error : "后台正在构建统一图版本…", "field-help"));
      return;
    }
    const [value, modularityOverview, agglomerativeOverview] = await Promise.all([
      api(route() + "/tasks/" + encodeURIComponent(task.task_id) + "/graph"),
      query("graph.community_overview", {task_id: task.task_id, algorithm: "modularity", community_limit: 8, nodes_per_community: 5}),
      query("graph.community_overview", {task_id: task.task_id, algorithm: "agglomerative", community_limit: 8, nodes_per_community: 5}),
    ]);
    if (epoch !== state.epoch || task.task_id !== state.task) return;
    const report = value.report, heading = node("div", undefined, "section-heading");
    const title = node("div"); title.append(node("h2", "迭代三 · 知识图谱构建结果"), node("p", "统一训练图已构建并校验 · 推荐、社区与链接分析共用此版本"));
    heading.append(title, node("span", "已发布", "badge succeeded"));
    const metrics = node("div", undefined, "graph-metrics");
    metrics.append(metric("事实节点", Object.values(report.fact_graph.nodes).reduce((a, b) => a + b, 0), "用户 + 电影 + 类型"),
      metric("事实边", Object.values(report.fact_graph.edges).reduce((a, b) => a + b, 0), "训练评分 + 电影类型"),
      metric("社区用户", report.community.modularity.eligible_users, `排除历史不足 ${number(report.community.modularity.excluded_users)} 人`),
      metric("产物大小", value.resource_usage.total_artifact_bytes / 1024 / 1024, `${value.resource_usage.files} 个文件 · MB`));
    const comparison = node("p", `UUCF NDCG@10 ${fmt(report.recommendation.uucf.ndcg_at_k)}；IICF NDCG@10 ${fmt(report.recommendation.iicf.ndcg_at_k)}；模块度 ${fmt(report.community.modularity.modularity)}。`, "field-help");
    const tools = node("div", undefined, "graph-tools");
    tools.append(recommendationTool(), communityTool(modularityOverview, agglomerativeOverview), linkTool(report.link_analysis.topic_pagerank.topic_names));
    const details = node("details"), summary = node("summary", "查看参数、测试指标与资源开销"), pre = node("pre");
    pre.textContent = JSON.stringify({configuration: report.configuration,
      final_test: {uucf: report.recommendation.uucf.test, iicf: report.recommendation.iicf.test},
      fit_seconds: {uucf: report.recommendation.uucf.seconds, iicf: report.recommendation.iicf.seconds,
        modularity: report.community.modularity.seconds, agglomerative: report.community.agglomerative.seconds},
      resource_usage: value.resource_usage, graph_version: value.artifact_ref.version}, null, 2);
    details.append(summary, pre);
    root.append(heading, metrics, comparison, details, tools);
  }

  window.graphWorkbench = {renderTask};
})();
