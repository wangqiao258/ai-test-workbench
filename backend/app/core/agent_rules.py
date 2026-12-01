"""whoami 下发的默认 AI 规则；项目可在设置页覆盖。"""

from app.core.frameworks import AD_HOC_FRAMEWORK, KNOWN_FRAMEWORKS

DEFAULT_RULES: tuple[str, ...] = (
    "测试入口见 project.entries（名称、地址、备注，可能是页面或接口）；"
    "接口地址以 OpenAPI 文档 server、实际请求或有效 HAR 为准，不要用入口地址直接拼接 operation.path",
    "动作需要参数或请求体先读 action.detail，不要猜；requirements/next 默认处理返回条目，勿问总数或全量读取",
    "按 actions 顺序执行；需求与接口关联由测试请求自动建立",
    "已测接口优先复用，未覆盖的再按 tag / q 检索；禁止猜端点，路径以 actions 为准",
    "摘要只用于选接口，生成用例前必须读 /operations/{id} 详情；勿拉全量 OpenAPI，导出仅在明确要求时使用；"
    "生成前读 requirement_detail 的 caseNodeids 与 associations，只补未覆盖场景，勿因 caseCount 多跳过需求",
    "Tavern marks 写 workbench:requirement:<需求ID>",
    "用例正文必须沉淀到项目测试仓库（project.testRepo.url，分支 testRepo.ref）："
    "生成后 commit 并 push，再上报 catalog；仓库未配置时先在项目设置填写",
    "catalog 只写索引，禁止只上报不落仓库；source(repo/ref/commit) 必须填实际仓库、"
    "分支和提交后的 commit",
    f"用例库接受任意框架名，建议用规范小写（如 {'、'.join(KNOWN_FRAMEWORKS)}）；"
    "catalog 不要用 script",
    f"临时脚本上报时 framework={AD_HOC_FRAMEWORK}，只留运行与证据，不进入用例库",
    "平台不执行测试：AI 自行选择框架（pytest、Tavern、Postman、Playwright、Cypress）"
    "在本机或外部环境执行，执行后通过 /ingest/v1/runs 上传结果与证据",
    "失败用例先归因再回写：findings 需含 nodeid、type、severity、root_cause、impact；"
    "regression/duplicate 只需 external_id、nodeid、related_finding_id 和证据，"
    "title/severity/summary/root_cause/impact/requirement_id 可省略，平台继承根 finding；"
    "平台会把它挂到原 finding 作为回归证据，不再生成新的待评审项；"
    "contract/regression/spec-mismatch 需带有效 exchange_index 或该用例已有 HAR，否则拒绝；"
    "先传不含 analysis 的 run、再传 HAR、等平台解析任务 succeeded 后再回写；"
    "type 仅 5 类：regression/spec-mismatch/contract/duplicate/flaky",
    "用例指纹由平台按 name + tags 计算；catalog 返回 duplicate 时直接复用 existing_nodeid，"
    "不要为新 nodeid 重复建用例；生成前读取 requirement_detail 的 cases.fingerprint/name 复用已有场景",
    "生成用例前先用 POST /ingest/v1/catalog mode=claim 预检：reuse 时复用 existing_nodeid，"
    "new 时才生成并登记；strict 项目 run 只接受已登记且非 script 用例",
    "证据优先上传原始 HAR（浏览器、Playwright、代理工具导出的均可）；"
    "无法抓包时随 run 内联 cases[].exchanges",
    "有效 HAR：合法 JSON，至少一条 http(s) 的 XHR/Fetch 请求，能按 path 关联到被测接口；"
    "静态资源、埋点、第三方请求不计入",
    "HAR 需在运行上传后按 nodeid 上传，解析结果会替换该用例已有交换记录",
    "测试凭据只引用名称：pytest/Playwright 读环境变量（os.environ / process.env），"
    "Tavern 用 {tavern.env_vars.KEY}；运行时从平台读取后注入环境变量，不要写死",
)
