"""
Sakura Studio - 公共工具模块

集中管理所有跨模块共享的工具函数，避免重复代码。
"""

import os
import sys
import logging
import imageio_ffmpeg


# ============================================================
# 日志系统
# ============================================================

def setup_logger(name: str = "sakura") -> logging.Logger:
    """配置并返回命名日志器"""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger  # 避免重复配置

    logger.setLevel(logging.INFO)

    fmt = logging.Formatter(f"[%(name)s] %(levelname)s %(message)s")

    # 控制台输出
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # 文件输出（自动创建日志目录）
    log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
    os.makedirs(log_dir, exist_ok=True)
    fh = logging.FileHandler(os.path.join(log_dir, f"{name}.log"), encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    return logger


logger = setup_logger("repost")


# ============================================================
# FFmpeg 工具
# ============================================================

def get_ffmpeg_exe() -> str:
    """
    获取 ffmpeg 可执行文件路径

    优先使用 imageio-ffmpeg 内置的 ffmpeg（自带，无需用户安装），
    回退到系统 PATH 中的 ffmpeg。
    """
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def get_ffmpeg_version() -> str:
    """获取 ffmpeg 版本号"""
    import re
    import subprocess

    exe = get_ffmpeg_exe()
    try:
        r = subprocess.run(
            [exe, "-version"], capture_output=True, text=True, timeout=10
        )
        first_line = r.stdout.split("\n")[0] if r.stdout else ""
        m = re.search(r"ffmpeg version (\S+)", first_line)
        return m.group(1) if m else "unknown"
    except Exception:
        return "unknown"