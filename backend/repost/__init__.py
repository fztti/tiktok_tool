"""
Sakura Studio - 搬运去水印模块 (Repost)

P0 核心能力：
  - L1 无水印源直拉 + 多 API 源轮询（parser.py）
  - L2 boxblur 预处理 + delogo 组合擦除（watermark_remover.py）
  - 转码标准化（normalizer.py）
  - FastAPI 路由（router.py）

增强特性（v2.0）：
  - 多源 L1 轮询：tikwm → tiktokio/snaptik → Playwright → yt-dlp
  - boxblur 边缘羽化 + delogo 组合滤镜链，减少半透明水印 artifacts
  - 自适应水印区域扩展，避免硬边过渡

设计原则：与原换色模块完全解耦，仅通过 app.include_router 挂载。
"""
