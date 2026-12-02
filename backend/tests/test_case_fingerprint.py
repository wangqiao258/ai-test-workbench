from app.services.ingestion import _case_fingerprint


def test_fingerprint_normalizes_name_and_tags() -> None:
    left = _case_fingerprint(["Smoke", "login"], "Login  OK", "a.yaml::login")
    right = _case_fingerprint(["login", "smoke"], "login ok", "b.yaml::other")
    assert left == right


def test_fingerprint_changes_with_tags() -> None:
    left = _case_fingerprint(["smoke"], "login", "a.yaml::login")
    right = _case_fingerprint(["regression"], "login", "a.yaml::login")
    assert left != right
