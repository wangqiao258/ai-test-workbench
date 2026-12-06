KNOWN_FRAMEWORKS: tuple[str, ...] = (
    "pytest", "tavern", "postman", "playwright", "cypress", "miniprogram-automator",
)
AD_HOC_FRAMEWORK = "script"
MAX_FRAMEWORK_LENGTH = 32


def normalize_framework(value: str | None) -> str:
    return (value or "").strip().lower()
