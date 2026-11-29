"""版本号由部署环境通过 APP_VERSION 注入，本地未注入时显示 dev。"""

import os

__version__ = os.environ.get("APP_VERSION", "").strip().removeprefix("v") or "dev"
