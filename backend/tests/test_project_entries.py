import pytest
from pydantic import ValidationError

from app.schemas.project import ProjectCreateIn, ProjectEntry


def test_project_entry_normalizes_fields() -> None:
    entry = ProjectEntry(name=" 小程序 ", url=" https://m.example.com/ ")

    assert entry.name == "小程序"
    assert entry.url == "https://m.example.com/"
    assert entry.note == ""


@pytest.mark.parametrize(
    "url",
    [
        "https://m.example.com",
        "ssh://root@10.0.0.1:22",
        "ftp://files.example.com",
        "mysql://user@10.0.0.1:3306/order",
        "10.0.0.1:3306 订单库",
    ],
)
def test_project_entry_accepts_any_connection_text(url: str) -> None:
    """入口是给 AI 读的连接信息备注，不限制协议。"""
    assert ProjectEntry(name="入口", url=url).url == url


def test_project_entry_requires_name_and_url() -> None:
    with pytest.raises(ValidationError):
        ProjectEntry(name="小程序", url="   ")
    with pytest.raises(ValidationError):
        ProjectEntry(name="   ", url="https://m.example.com")


def test_project_entry_rejects_overlong_url() -> None:
    with pytest.raises(ValidationError):
        ProjectEntry(name="小程序", url="h" * 513)


def test_project_entries_allow_duplicate_urls() -> None:
    payload = ProjectCreateIn(
        name="零售系统",
        entries=[
            {"name": "小程序", "url": "https://m.example.com"},
            {"name": "Web", "url": "https://m.example.com"},
        ],
    )

    assert len(payload.entries) == 2
