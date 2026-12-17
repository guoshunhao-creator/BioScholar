"""LLM 监控工具 — 配置模型"""

from __future__ import annotations

from pydantic import BaseModel


class LLMMonitorConfig(BaseModel):
    """LLM 监控配置，由调用方传入"""

    # 状态检测
    status_url: str = ""        # 专用状态接口，如 "http://llm.example.com:8000/v1/status"
    models_url: str = ""        # 通用模型列表接口，未配置 status_url 或其不可用时使用
    models_headers: dict[str, str] = {}  # 访问 models_url 的鉴权头
    default_model: str = ""     # 状态接口未返回模型名时的回退值
    status_timeout: float = 5.0

    # SSH 远程重启（全部为空则禁用重启功能）
    ssh_host: str = ""          # 如 "user@llm.example.com"
    deploy_dir: str = ""        # 如 "~/llm"
    deploy_script: str = ""     # 如 "python serve.py"
    conda_env: str = ""         # 如 "llm"
    ssh_timeout: float = 15.0
