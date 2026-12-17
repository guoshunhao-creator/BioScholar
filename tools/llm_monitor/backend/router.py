"""LLM 监控工具 — FastAPI 路由工厂

用法：
    from tools.llm_monitor.backend import create_llm_router, LLMMonitorConfig

    config = LLMMonitorConfig(status_url="http://host:port/v1/status", ...)
    app.include_router(create_llm_router(config), prefix="/api/llm")
"""

from __future__ import annotations

import asyncio
import logging

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .config import LLMMonitorConfig

log = logging.getLogger("llm_monitor")


def create_llm_router(config: LLMMonitorConfig) -> APIRouter:
    """根据配置创建 LLM 监控路由"""

    router = APIRouter()

    @router.get("/status")
    async def llm_status():
        """检测 LLM 服务是否可达"""
        can_restart = bool(config.ssh_host)
        error = "未配置状态检测地址"

        if config.status_url:
            try:
                async with httpx.AsyncClient(timeout=config.status_timeout, verify=False) as client:
                    resp = await client.get(config.status_url)
                    resp.raise_for_status()
                    data = resp.json()
                    return {
                        "status": "online",
                        "model": data.get("model", config.default_model),
                        "base_url": config.status_url,
                        "device": data.get("device"),
                        "gpu_memory": data.get("gpu_memory_used"),
                        "can_restart": can_restart,
                    }
            except Exception as e:
                error = str(e) or type(e).__name__

        if config.models_url:
            try:
                async with httpx.AsyncClient(timeout=config.status_timeout) as client:
                    resp = await client.get(config.models_url, headers=config.models_headers)
                    resp.raise_for_status()
                    return {
                        "status": "online",
                        "model": config.default_model,
                        "base_url": config.models_url,
                        "can_restart": can_restart,
                    }
            except Exception as e:
                error = str(e) or type(e).__name__

        return {
            "status": "offline",
            "error": error,
            "base_url": config.status_url or config.models_url,
            "can_restart": can_restart,
        }

    @router.post("/restart")
    async def llm_restart():
        """通过 SSH 远程重启 LLM 服务"""
        if not config.ssh_host:
            return JSONResponse(
                status_code=405,
                content={"error": "重启功能未配置"},
            )

        # 组装远程命令：杀掉旧进程 → 等待 → conda activate → 后台启动
        remote_cmd = (
            f"pkill -f '{config.deploy_script}' 2>/dev/null; "
            f"sleep 2; "
            f"cd {config.deploy_dir} && "
            f"conda activate {config.conda_env} && "
            f"nohup {config.deploy_script} > deploy.log 2>&1 &"
        )
        # 用 bash -lc 确保 conda 初始化可用
        ssh_cmd = ["ssh", config.ssh_host, "bash", "-lc", f"'{remote_cmd}'"]

        log.info("LLM 重启命令: %s", " ".join(ssh_cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *ssh_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=config.ssh_timeout
            )
            log.info("SSH stdout: %s", stdout.decode().strip())
            if stderr:
                log.warning("SSH stderr: %s", stderr.decode().strip())
            return {"message": "重启命令已发送，LLM 服务预计 30-60 秒后恢复"}
        except asyncio.TimeoutError:
            return {"message": "SSH 命令已发送（超时未等待完成），LLM 服务预计稍后恢复"}
        except Exception as e:
            log.error("LLM 重启失败: %s", e)
            return {"message": f"重启失败: {e}"}

    return router
