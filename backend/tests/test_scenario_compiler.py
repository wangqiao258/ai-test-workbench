from app.services.requirement_doc import ScenarioCompiler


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
