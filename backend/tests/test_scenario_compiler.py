from app.services.requirement_doc import METHOD_VARIANTS, ScenarioCompiler


def test_compile_extracts_business_scenarios_and_methods() -> None:
    text = (
        "标签查询支持按名称模糊匹配。\n"
        "只能查询当前租户、未删除的标签。\n"
        "分页每页最多 100 条。\n"
    )
    drafts = ScenarioCompiler.compile("sec1", "标签管理/查询条件", text, "business")

    assert len(drafts) == 3
    assert all(draft.key and draft.title for draft in drafts)
    methods = {item["method"] for draft in drafts for item in draft.methods}
    assert {"contract", "data", "permission", "boundary"} <= methods


def test_compile_risk_scene_requires_permission_and_negative() -> None:
    drafts = ScenarioCompiler.compile("sec2", "安全审计", "非法租户令牌不得读取其它租户数据。", "risk")
    methods = {item["method"] for item in drafts[0].methods}
    assert {"permission", "negative"} <= methods
    permission = next(item for item in drafts[0].methods if item["method"] == "permission")
    assert permission["minCases"] >= 2


def test_case_method_and_best_scenario_index() -> None:
    drafts = ScenarioCompiler.compile(
        "sec3", "标签管理", "支持按名称查询。跨租户不能查询同名标签。", "business"
    )
    assert ScenarioCompiler.method_for_case("跨租户标签不可见", ["tenant"]) == "permission"
    assert ScenarioCompiler.method_for_case("分页上限", ["page"]) == "boundary"
    assert ScenarioCompiler.method_for_case("标签查询成功", ["query"]) == "contract"
    index = ScenarioCompiler.best_index("跨租户标签不可见", ["tenant"], drafts)
    assert drafts[index].title.startswith("跨租户")


def test_cell_capacity_is_variant_count_not_arbitrary_number() -> None:
    """格子容量由变体词表决定，而不是写死的 2/3——这是防刷设计的基础。"""
    drafts = ScenarioCompiler.compile("sec4", "报名", "支持报名，校验权限与分页。", "business")
    for spec in drafts[0].methods:
        variants = METHOD_VARIANTS[spec["method"]]
        assert spec["maxCases"] == len(variants)
        assert [item["key"] for item in spec["variants"]] == list(variants)
        # 每个变体都要有中文说明，供 AI 挑选
        assert all(item["label"] for item in spec["variants"])


def test_variant_keys_are_unique_within_each_method() -> None:
    """同一手段内变体 key 不可重复，否则唯一索引会误伤正常用例。"""
    for method, variants in METHOD_VARIANTS.items():
        assert len(variants) == len(set(variants)), method
        assert all(key and key.isascii() and len(key) <= 24 for key in variants), method
