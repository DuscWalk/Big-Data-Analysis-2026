"use strict";
// Shared by both pages. The service records tasks, rules and files by identifier; readers see what they mean.
const $ = id => document.getElementById(id);
const node = (tag, text, className) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (className) e.className = className; return e; };
const words = (() => {
  const rules = {
    R01_FIELD_COUNT: "字段数量不对", R02_MISSING_REQUIRED: "缺少必填内容", R03_TRIM: "去掉多余空格",
    R04_IDENTIFIER: "编号格式不对", R04_MOVIE_IDENTIFIER: "电影编号格式不对", R05_USER_DOMAIN: "性别、年龄或职业取值无效",
    R06_MOVIE_GENRE: "电影类型无效", R07_GENRE_SET: "整理了类型写法", R08_RATING_DOMAIN: "评分不在 1 到 5",
    R09_TIMESTAMP_TYPE: "时间格式不对", R10_HISTORICAL_RANGE: "时间超出允许范围", R11_INTEGER_FORMAT: "统一了数字写法",
    R12_PARENT_MISSING_MOVIES: "找不到对应的电影", R12_PARENT_MISSING_USERS: "找不到对应的用户",
    R12_PARENT_REMOVED_MOVIES: "对应的电影已被隔离", R12_PARENT_REMOVED_USERS: "对应的用户已被隔离",
    R13_PARENT_CONFLICT_MOVIES: "对应的电影记录互相矛盾", R13_PARENT_CONFLICT_USERS: "对应的用户记录互相矛盾",
    R14_VALID_KEY_CONFLICT: "同一条数据内容互相矛盾", R15_DUPLICATE: "完全重复",
    UNVERIFIED_ZIP_FORMAT: "邮编写法少见", UNVERIFIED_TITLE_YEAR: "片名缺年份", AMBIGUOUS_TEXT_ENCODING: "疑似乱码",
  };
  const short = { "01": "字段数量不对", "02": "缺少必填内容", "03": "去掉多余空格", "04": "编号格式不对", "05": "用户信息取值无效", "06": "电影类型无效", "07": "类型整理", "08": "评分越界", "09": "时间格式不对", 10: "时间越界", 11: "数字写法统一", 12: "找不到对应的用户或电影", 13: "对应记录互相矛盾", 14: "内容互相矛盾", 15: "完全重复", 16: "邮编写法少见", 17: "片名缺年份", 18: "疑似乱码" };
  const rule = code => rules[code] || short[code.match(/^R(\d\d)/)?.[1]] || "其他问题";
  const files = {
    "users.jsonl": "清洗后的用户", "movies.jsonl": "清洗后的电影", "ratings.jsonl": "清洗后的评分", "dispositions.jsonl": "逐条处理记录",
    "quality.json": "质量分数明细", "report.md": "文字报告", "dataset-manifest.json": "数据说明",
  };
  const tables = { users: "用户", movies: "电影", ratings: "评分" };
  const dimensions = { Accurate: "准确性", Complete: "完整性", Unique: "唯一性", Consistent: "一致性", "Up-to-date": "时效性" };
  const genres = { Action: "动作", Adventure: "冒险", Animation: "动画", "Children's": "儿童", Comedy: "喜剧", Crime: "犯罪", Documentary: "纪录", Drama: "剧情", Fantasy: "奇幻", "Film-Noir": "黑色电影", Horror: "恐怖", Musical: "歌舞", Mystery: "悬疑", Romance: "爱情", "Sci-Fi": "科幻", Thriller: "惊悚", War: "战争", Western: "西部" };
  const tools = {
    "tasks.get": "查看任务进度", "artifacts.get": "读取报告内容", "artifacts.list": "列出结果", "governance.run": "提交清洗", "governance.configs": "查看清洗方案",
    "governance.configure": "保存清洗方案", "governance.set_default": "设置默认方案", "datasets.describe": "查看数据说明", "datasets.versions": "查看已登记的数据",
    "analysis.run": "提交分析", "analysis.models": "查看已有模型", "analysis.report": "读取分析报告", "analysis.sources": "查看可用数据",
    "classification.decision_tree": "用决策树预测", "classification.svm": "用 SVM 预测", "clustering.kmeans": "用 K-Means 分群", "clustering.dbscan": "用 DBSCAN 分群",
    "reduction.pca": "用 PCA 降维", "reduction.svd": "用截断 SVD 降维",
  };
  const tool = name => tools[name] || tools[name.replace("_", ".")] || "查询数据";
  const genre = name => genres[name] || name;
  const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const genreList = new RegExp("(^|[、，：为]\\s?)(" + Object.keys(genres).map(escape).join("|") + ")(?=[、，。；（）]|$)", "gm");
  // Sent by the page itself once a cleaning task finishes; the wording is part of stored requests.
  const automatic = ["请读取这次任务的实际质量摘要，解释五维前后变化、数据处置损失、时间边界与仍无法核验的问题。", "解释这次清洗结果"];
  const asked = text => text.trim() === automatic[0] ? automatic[1] : text.trim();
  const sentences = [
    automatic,
    [/已受理任务：[0-9a-f、]+。后台将按工作流执行，受理不代表计算完成。请在运行与结果面板查看进度；产物发布后会自动请求结果解释。/g, "已提交，完成后会在这里说明结果。"],
    [/已受理任务：[0-9a-f、]+。/g, "已提交。"],
    [/依据任务 [0-9a-f]{32} 的已发布质量报告/g, "这次清洗的质量报告"],
    ["四项约束代理分数上升不证明原始事实真实；分母会随隔离和去重改变。没有另算综合分。", "前四项分数上升只说明保留的数据通过了检查，不保证内容真实；隔离和去重也会改变参与计算的总数。没有另算综合分。"],
    ["三表最终处置（每条输入只有一个最终去向）", "三张表的去向（每条记录只算一次）"],
    ["输入 = 保留 + 修复 + 去重 + 隔离；输出 = 保留 + 修复。隔离和去重不能算作修复。", "隔离和去重都不算修复。"],
    ["这些处置分别计数；输出变少不能统一描述为去重或修复。", ""],
    ["评分父表引用问题（R12）", "找不到对应用户或电影的评分"],
    ["标签可重叠，这不是去重后的受影响行数；不能与隔离行数相加。", "同一条评分可能命中几项，所以这不是受影响的条数，也不能和隔离条数相加。"],
    [/次原因命中/g, "次"],
    ["PARENT_MISSING 表示原始父表缺少该键；PARENT_REMOVED 表示该键在父表治理后未保留。", "“找不到”指原始数据里没有；“已被隔离”指对应的用户或电影在清洗时被隔离。"],
    [/时效性使用固定历史参照 (\d{4}-\d\d-\d\d \d\d:\d\d)，回看 ([\d,]+) 秒。/g, (_, at, seconds) => "时效性以 " + at + " 为准，往回看 " + Math.round(Number(seconds.replaceAll(",", "")) / 86400) + " 天。"],
    [/新鲜窗口为 \[(\d{4}-\d\d-\d\d \d\d:\d\d), (\d{4}-\d\d-\d\d \d\d:\d\d)\]，两端均包含。/g, "也就是 $1 到 $2 之间的评分才算新。"],
    [/时效性历史窗口 \[(\d{4}-\d\d-\d\d \d\d:\d\d), (\d{4}-\d\d-\d\d \d\d:\d\d)\]（两端包含）。/g, "$1 到 $2 之间的评分才算新。"],
    ["只有评分表参与时效性；另外两表不适用。治理不会让历史事件变新，也不能为提高分数改写时间或评价窗口。", "只有评分表算时效性。清洗不会改变评分时间。"],
    [/T1 = \d+（(\d{4}-\d\d-\d\d \d\d:\d\d)）；T2 = \d+（(\d{4}-\d\d-\d\d \d\d:\d\d)）。/g, "训练期到 $1 为止，验证期到 $2 为止，之后是测试期。"],
    [/训练 t ≤ T1：([\d,]+) 行；验证 T1 < t ≤ T2：([\d,]+) 行；测试 t > T2：([\d,]+) 行。/g, "训练集 $1 条，验证集 $2 条，测试集 $3 条。"],
    [/时间分区仅登记过滤条件，尚未物化；训练工具必须按 T1 过滤，不能使用全量评分拟合。/g, "三段只记了时间界线，没有另存成文件；训练时只能用训练期的评分。"],
    ["统计量和特征变换只能在训练分区拟合；验证用于选参，测试用于最终评价，不能先用全量评分拟合。", "训练集用于训练，验证集用于选参数，测试集只用于最终评估。"],
    ["Accurate 是值约束代理，不能核验用户人口属性或电影事实的真实性。", "准确性只检查取值是否合规，不能核实用户资料和电影信息。"],
    ["前后使用相同公式；分母随隔离和去重而变化，得分改善不等于信息已恢复。", "清洗前后用同一套公式，但参与计算的总数变了；分数变高不代表信息已恢复。"],
    ["保留合法的不同时间评分；冲突组中无可靠依据判断的记录全部隔离。", "互相矛盾又无法判断对错的记录全部隔离。"],
    ["异常邮编、未附年份的标题和疑似混合编码只记录警告，未猜测补全或改写。", "邮编写法少见、片名缺年份、疑似乱码的记录只提醒，未修改。"],
    ["预测对象为已发生评分条件下 rating>=4，不是观影概率，也不证明推荐效果。", "预测的是看过并打分时会不会给 4 分以上，不预测会不会去看，也不证明推荐有效。"],
    ["历史特征只使用严格更早的训练期事件；同秒评分互不可见。验证和测试历史均冻结于 T1。", "每次预测只用更早的评分。"],
    ["标准化和画像仅在训练期拟合；分类参数按验证 F1 选择，测试只在选定后评价。", "参数按验证集的 F1 选出，测试集只在选定之后用一次。"],
    ["决策树概率未校准；线性 SVM 返回决策分数，不解释为概率。", "决策树的概率未校准；SVM 给出决策分数，不是概率。"],
    ["聚类与降维描述训练期用户，不使用测试标签；内部指标不能证明真实群体或业务效果。", "分群和降维只描述训练期的用户，指标高不代表这些人群真实存在。"],
    ["PCA 使用中心化标准画像，截断 SVD 使用未中心化的缩放画像；保留方差衡量线性投影信息，不能理解为业务信息保留。", "PCA 先减去平均值，截断 SVD 不减；方差保留率只衡量数值变化，不等于业务信息。"],
    ["DBSCAN 噪声点不纳入簇质量指标；噪声率单独报告。不同表示的距离空间不同，指标不可直接判定算法优劣。", "DBSCAN 未归群的用户不计入分群指标。两种方法的距离算法不同，不能只凭指标比较优劣。"],
    ["资源开销为本机实测用时、数组字节及文件大小；不是进程峰值内存。", "用时和大小为当时实测，不含内存峰值。"],
    ["模型输出被截断，未执行不完整的工具调用。", "回答过长，已被截断。请缩小问题范围后重试。"],
    [/模型服务返回 HTTP \d+；本次模型回答未完成。/g, "模型服务返回错误，回答未完成。"],
    ["模型调用超时；已受理任务仍可查询。", "模型服务超时，回答未完成。已提交的任务不受影响。"],
    ["无法连接模型服务；已受理任务仍可查询。", "无法连接模型服务。已提交的任务不受影响。"],
    ["模型响应格式无效，未执行无法验证的调用。", "模型服务返回的格式有误，回答未完成。"],
    ["尚未配置模型服务；任务和报告查询仍可使用。", "未设置模型服务。已有结果仍可查看。"],
    ["服务重启中断了回答；已受理任务仍可查询，不会自动重提。", "服务重启，回答未完成。已提交的任务不受影响。"],
    ["本轮已读取的治理证据不能确认问题中的其他结论，或尚无对应的解释要点；这些部分无法据此作答。", "问题的其他部分无法从现有结果得出。"],
    ["返回数量少于请求；这里只展示已发布产物中符合筛选/分页条件的现有样例。", "符合条件的只有这些。"],
    ["当前报告或所选范围未提供符合条件的样例，不能据此认定总体不存在这类记录。", "报告里没有保存这类示例，不代表数据里没有。"],
    [/来源异常样例（([^，）]+)，本次返回 (\d+) 条；有限样例不能推算总体）/g, "有问题的原始记录（$1，$2 条，只是举例）"],
    [/清洗数据样例（([^，）]+)，本次返回 (\d+) 条；有限样例不能推算总体）/g, "清洗后的记录（$1，$2 条，只是举例）"],
    ["已读取的来源样例（有限代表样例，不能推算总体）", "几条原始记录（只是举例）"],
    ["各表原因命中（可重叠，不是互斥处置量）", "各种问题出现的次数（一条记录可能有几种问题）"],
    ["R14 是合法同键候选之间仍存在冲突，无法判定者隔离；R15 是规范化后完全相同记录的去重。", "互相矛盾又无法判断对错的全部隔离；完全重复的保留一条。"],
    [/未自动判定的警告（不等同于隔离原因）|警告记录（是否隔离以本任务规则与处置为准）/g, "仅提醒的问题"],
    ["邮编格式、标题年份、疑似混合编码只记录警告；没有猜测补全原始事实。", "这些只提醒，未修改。"],
    ["规范化操作历史（可能与最终隔离或去重重叠）", "整理过的写法（有些记录后来仍被隔离或去重）"],
    ["操作次数不等于修复后输出行数；最终 repaired 数量见三表处置。", "整理的次数不等于修复的条数。"],
    ["已发布报告的局限", "这些结果的局限"],
    [/历史参照固定于 (\d{4}-\d\d-\d\d) \d\d:\d\d，时效性不代表相对于今天的新鲜程度。/g, "时效性以 $1 为基准，不代表相对今天的新旧。"],
    ["Accurate 是值约束通过数 / 应检查约束数；Complete 是完整必需槽位 / 期望槽位；Unique 是不同合法业务键 / 全部行；Consistent 是结构、值域、时间、同键及跨表约束全部通过的行 / 全部行。",
      "准确性：取值合规的比例。完整性：必填内容没有缺的比例。唯一性：没有重复的比例。一致性：格式、取值、时间和三张表的对应关系全都对得上的比例。"],
    ["前后使用同一配置；隔离无效或无法判定的记录、去掉重复和规范化可修复值，会改变被评价的数据及分母。满分只表明保留数据通过已实现约束，不证明人口属性、标题等事实真实，也不证明没有选择偏差。",
      "清洗前后用同一套公式，但隔离和去重会改变参与计算的总数。满分只说明保留的数据通过了检查，不保证内容真实。"],
    ["前后使用同一套约束公式。清洗通过隔离非法/冲突记录、去重及确定性修复改变评价对象和分母；四项满分只表示保留数据通过这些约束。",
      "清洗前后用同一套公式，但隔离和去重会改变参与计算的总数；满分只说明保留的数据通过了检查。"],
    ["得分衡量已实现约束，不能证明事实真实。", "分数只说明数据通过了检查，不保证内容真实。"],
    [/评分输入 ([\d,]+) 行，输出 ([\d,]+) 行，保留率为 ([\d.]+%)。隔离 ([\d,]+) 行，占输入的 ([\d.]+%)；去重 ([\d,]+) 行，修复后输出 ([\d,]+) 行。/g, "评分原有 $1 条，保留 $2 条（$3）。隔离 $4 条（$5），去重 $6 条，修复后保留 $7 条。"],
    [/：输入 ([\d,]+)，输出 ([\d,]+)；保留 ([\d,]+)、修复后输出 ([\d,]+)、去重 ([\d,]+)、隔离 ([\d,]+)。/g, "：$1 条中保留 $2 条（其中修复 $4 条），去重 $5 条，隔离 $6 条。"],
    [/× 100 = ([\d.]+) 分（窗口内占比 [\d.]+%）/g, "= $1%"],
    [/用户 (\d+) 对电影 (\d+) 为高分（评分不低于 4）。/g, "用户 $1 会给电影 $2 打高分（4 分以上）。"],
    [/用户 (\d+) 对电影 (\d+) 为低于 4 分。/g, "用户 $1 不会给电影 $2 打高分（低于 4 分）。"],
    [/未校准的高分概率 ([\d.]+%)/g, "打高分的概率 $1（未校准）"],
    ["这名用户的训练期历史不足，预测可靠性有限。", "这位用户此前的评分太少，预测不太可靠。"],
    ["噪声点，未归入稳定群体", "未归群"], [/个非噪声群体/g, "群"], [/噪声比例/g, "未归群比例"], ["解释方差保留", "方差保留率"], ["的解释方差", "的方差"],
    ["这些指标来自实际评价。预测不代表真实偏好已经得到验证；聚类和降维只是训练期数据的统计描述。", "预测不等于真实喜好；分群和降维只描述已有评分。"],
    ["预测针对已发生评分条件下的高分标签，不能证明真实偏好或推荐效果。", "预测的是看过并打分时会不会给高分，不证明推荐有效。"],
    ["分群只描述训练期历史，不代表真实身份、固定偏好或后续行为。", "分群只描述已有的评分，不代表这些人以后也这样。"],
    ["轮廓系数等内部指标不能证明群体真实存在或有业务价值。", "分群指标高不代表这些人群真实存在。"],
    ["噪声点不参与簇质量指标，必须同时查看噪声覆盖率。", "未归群的用户不计入分群指标，需同时看未归群比例。"],
    ["解释方差衡量线性投影信息，不能等同于业务信息保留；图中只显示前两个分量。", "方差保留率只衡量数值变化；图里只画了前两维。"],
    ["降维只描述训练期用户画像，不反映之后的偏好变化；不同空间的聚类指标不能直接判定算法优劣。", "降维只描述已有的评分；压缩前后的分群指标不能直接比较。"],
    [/本次质量依据为仓库保存的同生产任务验收摘要.*?逐项明细。/g, "这份数据的质量依据来自当时保存的验收摘要，没有逐项明细。"],
  ];
  const people = {
    age: { 1: "18 岁以下", 18: "18–24 岁", 25: "25–34 岁", 35: "35–44 岁", 45: "45–49 岁", 50: "50–55 岁", 56: "56 岁以上" },
    work: ["其他", "教育工作者", "艺术家", "行政文员", "大学生", "客服", "医疗人员", "管理人员", "农民", "主妇或主夫", "中小学生", "律师", "程序员", "退休", "销售", "科学家", "自雇", "技术人员", "手工业者", "待业", "作家"],
  };
  const outcomes = { kept: "保留", repaired: "修复后保留", deduplicated: "去重", quarantined: "隔离" };
  const day = seconds => new Date(seconds * 1000).toISOString().slice(0, 10);
  const line = source => (tables[source.file_name?.split(".")[0]] || "原始") + "表第 " + source.line.toLocaleString("zh-CN") + " 行";
  const row = item => [
    item.title, item.genres && item.genres.map(genre).join("、"),
    item.gender && (item.gender === "F" ? "女" : "男"), item.age_code !== undefined && people.age[item.age_code], item.occupation_code !== undefined && people.work[item.occupation_code],
    item.zip_code && "邮编 " + item.zip_code, item.rating !== undefined && "用户 " + item.user_id + " 给电影 " + item.movie_id + " 打了 " + item.rating + " 分", item.timestamp && day(item.timestamp),
  ].filter(Boolean).join("，");
  // Older replies paste service records into the text. Known shapes become a sentence; anything else goes.
  function record(value) {
    if (Array.isArray(value?.items)) return value.items.map((item, index) => index + 1 + ". " + (item.raw_preview ? "`" + item.raw_preview + "`" : row(item)) +
      (item.source_ref ? "（" + line(item.source_ref) + "）" : "") + (item.disposition ? "：" + (outcomes[item.disposition] || "已处理") + (item.reasons?.length ? "，因为" + item.reasons.map(rule).join("、") : "") : "")).join("\n");
    if (value?.line) return line(value);
    return row(value || {}) || "详细内容在下载文件里";
  }
  function unpack(text) {
    let out = "", from = 0;
    for (let at = text.indexOf("{"); at >= 0; at = text.indexOf("{", from)) {
      let depth = 0, quoted = false, end = at;
      for (; end < text.length; end++) {
        const c = text[end];
        if (quoted) { if (c === "\\") end++; else if (c === '"') quoted = false; }
        else if (c === '"') quoted = true;
        else if (c === "{") depth++;
        else if (c === "}" && !--depth) break;
      }
      let value;
      try { value = JSON.parse(text.slice(at, end + 1)); } catch { out += text.slice(from, at + 1); from = at + 1; continue; }
      out += text.slice(from, at) + record(value); from = end + 1;
    }
    return out + text.slice(from);
  }
  // Groups are numbered from 0 in the records; letters cannot be mistaken for a count.
  const group = index => index < 0 ? "未归群" : index < 26 ? String.fromCharCode(65 + index) + " 群" : "第 " + (index + 1) + " 群";
  const films = new Map();
  const film = id => films.has(Number(id)) ? "《" + films.get(Number(id)) + "》" : "电影 " + id;
  // Messages that name a film next to its number teach the page what to call it.
  const learn = text => { for (const [, title, id] of String(text).matchAll(/《([^》\n]+)》\s*[（(]\s*电影\s*(\d+)\s*[）)]/g)) films.set(Number(id), title); };
  const stages = { "prepare-inputs": "核对输入", "before-parents": "检查用户和电影", "before-ratings": "检查评分", "before-metrics": "给原始数据打分", "clean-parents": "清洗用户和电影", "clean-ratings": "清洗评分", "after-groups": "复查清洗结果", "after-metrics": "给清洗后数据打分", "verify-and-export": "核对并导出", published: "完成" };
  const keys = {
    ...stages, succeeded: "已完成", running: "进行中", accepted: "已受理", stage: "阶段",
    quality_report: "质量报告", interpretation_facts: "解读要点", updated_at: "更新时间", created_at: "创建时间", task_id: "任务编号", artifact_id: "结果编号", artifacts: "结果列表",
    train_end: "训练截止", validation_end: "验证截止", timestamp_min: "最早时间", timestamp_max: "最晚时间", reference_time: "参照时间", window_seconds: "时间范围",
    conflict_groups: "互相矛盾的组", repeated_key_extra_rows: "多余的重复行", "filter-by-timestamp": "按时间筛选", "valid-first-isolate-conflicts": "先取有效、矛盾的整组隔离",
  };
  const keyList = new RegExp("`?\\b(" + Object.keys(keys).sort((a, b) => b.length - a.length).join("|") + ")\\b`?", "g");
  const reference = "`?[\\w.-]+`?\\s?@\\s?`?sha-?256[-:][0-9a-f]+(?:(?:…|\\.\\.\\.)[0-9a-f]*)?`?";
  const isoTime = text => text.replace(/(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(?::\d\d)?(?:\.\d+)?(?:\+00:00|Z| UTC)/g, "$1 $2");
  function plain(text) {
    let value = isoTime(unpack(String(text ?? "")));
    for (const [from, to] of sentences) value = value.replace(from, to);
    value = value
      // Lines and table rows that only name an identifier say nothing once it is gone.
      .replace(new RegExp("^[^\\n：|]{1,12}：\\s*" + reference + "\\s*$\\n?", "gm"), "")
      .replace(new RegExp("^\\|[^|\\n]*\\|\\s*(?:" + reference + "|`?[0-9a-f]{32}`?)(?:（[^）]*）)?\\s*\\|.*$\\n?", "gm"), "")
      .replace(/`?\bjob_(?:\d+_\d+|\.\.\.|…)(?:_\d+)?`?/g, "—").replace(/，—(?=[）)])/g, "")
      .replace(/`?\b[0-9a-f]{32}\.quality(?:@sha256-[0-9a-f]+(?:(?:…|\.\.\.)[0-9a-f]*)?)?`?/g, "这份质量报告")
      .replace(/、?`?governance\.(?:rules|metrics|split)@sha256-[0-9a-f]+(?:(?:…|\.\.\.)[0-9a-f]*)?`?/g, "")
      .replace(/([（]?)`?\b(?:9[4-9]|10)\d{7,8}\b`?[，（](\d{4}-\d\d-\d\d(?: \d\d:\d\d)?)(）?)/g, (_, open, date, close) => open && close ? "（" + date + "）" : date)
      .replace(/([\d ]{4,}) ?s（(\d+ 天)）/g, " $2").replace(/`?\b(\d{5,})`?\s?s\b/g, (_, seconds) => Math.round(seconds / 86400) + " 天")
      .replace(/(^|[^:\d])`?((?:9[4-9]|10)\d{7,8})`?(?![:\d])/g, (part, before, seconds) => seconds > 946e6 && seconds < 11e8 ? before + day(seconds) : part)
      .replace(keyList, (_, key) => keys[key])
      .replace(/^.*\bapplication_\d+_\d+.*$\n?/gm, "")
      .replace(/`?\bR\d\d(?:\/R\d\d)*`? (?=[\u4e00-\u9fff])(?!类(?!型)|是|表示|为|指|命中|等|共|有)/g, "")
      .replace(/(Accurate|Complete|Unique|Consistent|Up-to-date)\s*（(?:准确性|完整性|唯一性|一致性|时效性)[^）]*）/g, "$1")
      .replace(/\b(Accurate|Complete|Unique|Consistent|Up-to-date)\b/g, name => dimensions[name])
      .replace(/\b(users|movies|ratings) \/ /g, (_, name) => tables[name] + "：")
      .replace(/、?`?表名\/Rxx_\*`?/g, "")
      .replace(/变化 (-?\d+\.\d+)/g, (_, change) => "变化 " + Number(change).toFixed(2))
      .replace(/`?(?:users|movies|ratings|表名)\/(R\d\d\w*)`?/g, "$1")
      .replace(/`?\b(R\d\d_[A-Z_]+|UNVERIFIED_[A-Z_]+|AMBIGUOUS_[A-Z_]+)\b`?/g, (_, code) => rule(code))
      .replace(/`?\bR(\d\d)(?:_xx|_\*)?\b`?/g, (part, code) => short[code] || part)
      .replace(/`?\b([a-z-]+\.(?:jsonl|json|md))\b`?/g, (part, name) => files[name] || part)
      .replace(/`?\b([a-z]+[._][a-z_]+)\b`?/g, (part, name) => tools[name] || tools[name.replace("_", ".")] ? "「" + tool(name) + "」" : part)
      .replace(/\s?[（(]?(?:版本\s*)?`?\b(?:[\w.-]+@)?sha-?256[-:][0-9a-f]+(?:(?:…|\.\.\.)[0-9a-f]*)?`?[）)]?/g, "")
      .replace(/(?:本次)?任务\s*`?[0-9a-f]{32}`?/g, "这个任务")
      .replace(/`?\b[0-9a-f]{32}\b`?/g, "")
      .replace(/（`?ml-1m\.raw`?）/g, "").replace(/`?ml-1m\.raw`?/g, "原始数据")
      .replace(/`?governance\.(?:rules|metrics|split)`?/g, "清洗方案")
      .replace(/\b(?:users|movies|ratings)（(用户|电影|评分)[^）]*）/g, "$1")
      .replace(/\b(users|movies|ratings)\b/g, name => tables[name])
      .replace(/\bquarantined\b/g, "隔离").replace(/\bdeduplicated\b/g, "去重").replace(/\brepaired\b/g, "修复").replace(/\bkept\b/g, "保留")
      .replace(/\bT1\b/g, "训练截止").replace(/\bT2\b/g, "验证截止").replace(/\bUserID\b/gi, "用户").replace(/\bMovieID\b/gi, "电影")
      .replace(genreList, (_, before, name) => before + genre(name))
      .replace(/(?:群体|簇) ?(\d+)(?=[：:，。；、（(]|$| 的)/gm, (_, index) => group(Number(index)))
      .replace(/(^|[^（(])电影 (\d+)(?![\d,]| ?[条部行])/gm, (_, before, id) => before + film(id))
      .replace(/-?\d+\.\d{5,}/g, number => Math.abs(number) < 1 ? String(Number(Number(number).toFixed(4))) : Number(number).toFixed(2))
      .replace(/\btrain(?= [\d,]{3,})/g, "训练").replace(/\bvalidation(?= [\d,]{3,})/g, "验证").replace(/\btest(?= [\d,]{3,})/g, "测试").replace(/\bn\/a\b/g, "不适用")
      .replace(/[^\s，。；：]{2,8}：[、\s]*；/g, "").replace(/固定为\s*(?=[，。；])/g, "固定").replace(/结果列表\s*列表/g, "结果列表").replace(/(\u300d\([^)\n]*\))`/g, "$1")
      .replace(/([\u4e00-\u9fff，；：」]) +(?=[\u4e00-\u9fff（「])/g, "$1").trim();
    return value;
  }

  function inline(parent, text) {
    for (const part of text.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g)) {
      if (!part) continue;
      if (/^\*\*.+\*\*$/.test(part)) { const strong = node("strong"); inline(strong, part.slice(2, -2)); parent.append(strong); }
      else if (/^`.+`$/.test(part)) parent.append(node("code", part.slice(1, -1)));
      else if (/^\[.+\]\(.+\)$/.test(part)) parent.append(part.slice(1, part.indexOf("](")));
      else parent.append(part);
    }
    return parent;
  }
  const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
  // The subset of Markdown the assistant writes. Everything becomes text nodes; no HTML is interpreted.
  function markdown(text) {
    const box = node("div", undefined, "prose"), lines = String(text).replace(/\r/g, "").split("\n");
    let paragraph = [], lists = [];
    const flush = () => {
      if (!paragraph.length) return;
      if (paragraph.length > 1 && /[：:]$/.test(paragraph[0])) box.append(inline(node("h4"), paragraph.shift().slice(0, -1)));
      const p = node("p");
      paragraph.forEach((line, index) => { if (index) p.append(node("br")); inline(p, line); });
      box.append(p); paragraph = [];
    };
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i], item = line.match(/^(\s*)([-*•]|\d+[.、)])\s+(.*)$/);
      if (/^\s*```/.test(line)) {
        flush(); lists = []; const code = [];
        while (++i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i]);
        box.append(node("pre", code.join("\n")));
      } else if (/^\s*\|.*\|\s*$/.test(line) && /^[\s|:-]+$/.test(lines[i + 1] || "")) {
        flush(); lists = []; const wrap = node("div", undefined, "table-scroll"), table = node("table"), head = node("thead"), body = node("tbody"), row = node("tr");
        const rows = []; const titles = cells(line); i++;
        while (/^\s*\|/.test(lines[i + 1] || "")) rows.push(cells(lines[++i]));
        const kind = titles.map((_, column) => rows.some(r => !/^[-+−]?[\d,.]+\s?%?$|^—?$/.test((r[column] || "").replaceAll("*", ""))) ? "text" : "");
        titles.forEach((title, column) => row.append(inline(node("th", undefined, kind[column]), title)));
        for (const values of rows) { const tr = node("tr"); titles.forEach((_, column) => tr.append(inline(node("td", undefined, kind[column]), values[column] || ""))); body.append(tr); }
        head.append(row); table.append(head, body); wrap.append(table); wrap.tabIndex = 0; box.append(wrap);
      } else if (/^\s*(?:---+|\*\*\*+)\s*$/.test(line)) { flush(); lists = []; box.append(node("hr")); }
      else if (/^#{1,6}\s+/.test(line)) { flush(); lists = []; box.append(inline(node("h4"), line.replace(/^#+\s+/, "").replace(/\*\*/g, ""))); }
      else if (item) {
        flush();
        const indent = item[1].length, ordered = /\d/.test(item[2]);
        while (lists.length && lists.at(-1).indent > indent) lists.pop();
        if (!lists.length || lists.at(-1).indent < indent) {
          const list = node(ordered ? "ol" : "ul");
          (lists.at(-1)?.list.lastElementChild || box).append(list); lists.push({ indent, list });
        } else if (lists.at(-1).list.tagName !== (ordered ? "OL" : "UL")) {
          const parent = lists.at(-1).list.parentElement; lists.pop(); const list = node(ordered ? "ol" : "ul"); parent.append(list); lists.push({ indent, list });
        }
        const li = inline(node("li"), item[3]); if (ordered) li.value = parseInt(item[2], 10); lists.at(-1).list.append(li);
      } else if (!line.trim()) flush();
      else if (lists.length && /^\s{2,}/.test(line)) lists.at(-1).list.lastElementChild.append(inline(node("p"), line.trim()));
      else { lists = []; paragraph.push(line.trim().replace(/^>\s?/, "")); }
    }
    flush();
    return box;
  }
  // Raw service records are only ever handed out as a file.
  function rawDownload(label, name, load) {
    const button = node("button", label, "text-button"); button.type = "button";
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const link = node("a"); link.download = name;
        link.href = URL.createObjectURL(new Blob([JSON.stringify(await load(), null, 2)], { type: "application/json" }));
        link.click(); setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      } finally { button.disabled = false; }
    });
    return button;
  }
  return { asked, rule, files, tables, dimensions, people, stages, group, film, learn, genre, tool, plain, markdown, rawDownload };
})();
