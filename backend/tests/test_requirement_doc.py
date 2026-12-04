from app.services.requirement_doc import RequirementDoc


def test_keys_stable_when_lines_shift() -> None:
    before = RequirementDoc("# 登录\n正文\n## 密码\n细节")
    after = RequirementDoc("# 登录\n新增一行\n正文\n## 密码\n细节")
    assert [node.key for node in before.nodes] == [node.key for node in after.nodes]


def test_path_and_leaf() -> None:
    doc = RequirementDoc("# 登录\n## 密码\n### 错误提示\n正文\n## 验收\n正文")
    assert doc.nodes[2].path == ("登录", "密码", "错误提示")
    assert [node.leaf for node in doc.nodes] == [False, False, True, True]


def test_duplicate_headings_get_distinct_keys() -> None:
    doc = RequirementDoc("# A\n## 参数\n正文\n## 参数\n正文")
    assert doc.nodes[1].key != doc.nodes[2].key


def test_document_without_headings() -> None:
    doc = RequirementDoc("只有正文")
    assert doc.nodes == []
    assert doc.leaves() == []


def test_split_ref_uses_last_hash() -> None:
    assert RequirementDoc.split_ref("PRD#1.md#abc") == ("PRD#1.md", "abc")
    assert RequirementDoc.split_ref("PRD.md") == ("PRD.md", "")
