"""LLM 监控工具 — 可复用的 FastAPI 路由模块

用法：
    from tools.llm_monitor.backend import create_llm_router, LLMMonitorConfig

    config = LLMMonitorConfig(
        status_url="http://llm.example.com:8000/v1/status",
        ssh_host="user@llm.example.com",
        deploy_dir="~/llm",
        deploy_script="python serve.py",
        conda_env="llm",
    )
    app.include_router(create_llm_router(config), prefix="/api/llm")
"""

from .config import LLMMonitorConfig
from .router import create_llm_router

__all__ = ["LLMMonitorConfig", "create_llm_router"]
