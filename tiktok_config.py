"""
TikTok 批量搬运 - 全局配置模块

管理：
  - 代理设置（访问 TikTok 可能需要）
  - Playwright 浏览器路径

使用方法：
  1. 复制 .env.example 为 .env
  2. 可选：配置代理（在中国大陆访问 TikTok 需要）
  3. 确保 Playwright 浏览器已安装（python -m playwright install chromium）

注意：本模块不再需要 ms_token，搜索引擎使用 Playwright 浏览器自动化，
     浏览器自动处理所有反爬参数（X-Bogus、msToken 等）。
"""
import os
import sys
from pathlib import Path

# 尝试加载 .env 文件
try:
    from dotenv import load_dotenv
    env_path = Path(__file__).parent / '.env'
    if env_path.exists():
        load_dotenv(env_path, encoding='utf-8')
    else:
        # 也尝试加载 .env.example（如果 .env 不存在）
        example_path = Path(__file__).parent / '.env.example'
        if example_path.exists():
            load_dotenv(example_path, encoding='utf-8')
except ImportError:
    pass


# === 可选：代理配置 ===
# 在中国大陆访问 TikTok 通常需要代理
# 格式: http://127.0.0.1:7890 或 socks5://127.0.0.1:1080
PROXY_URL = os.environ.get('TIKTOK_PROXY_URL', '')

# === 可选：Playwright 浏览器路径 ===
# 如果 playwright 浏览器安装在非标准位置，在此指定
PLAYWRIGHT_BROWSERS_PATH = os.environ.get(
    'PLAYWRIGHT_BROWSERS_PATH',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'playwright_browsers')
)

# === 可选：Redis 缓存配置 ===
# 配置后搜索结果会缓存到 Redis，下次搜索同一关键词时直接返回
# 不配置则自动使用进程内内存缓存（服务重启后清空）
# 格式: redis://127.0.0.1:6379/0
REDIS_URL = os.environ.get('REDIS_URL', '')

# === 缓存 TTL 配置（秒）===
# 搜索结果缓存过期时间，默认 300 秒（5 分钟）
CACHE_TTL = int(os.environ.get('CACHE_TTL', '300'))


def validate_config() -> list:
    """
    检查配置是否完整，返回缺失/错误信息列表

    Returns:
        list[str]: 错误信息列表，为空则表示配置正常
    """
    errors = []

    # 检查 Playwright 浏览器是否安装
    if PLAYWRIGHT_BROWSERS_PATH:
        browsers_dir = Path(PLAYWRIGHT_BROWSERS_PATH)
        if not browsers_dir.exists() or not any(browsers_dir.iterdir()):
            # 也检查默认安装路径
            default_path = Path.home() / 'AppData' / 'Local' / 'ms-playwright'
            if not default_path.exists() or not any(default_path.iterdir()):
                errors.append(
                    'Playwright 浏览器未安装！\n'
                    '请运行: python -m playwright install chromium'
                )

    return errors