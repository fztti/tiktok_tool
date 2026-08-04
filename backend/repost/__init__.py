"""
Sakura Studio - 搬运去水印模块 (Repost)

P0 核心能力：
  - L1 无水印源直拉（parser.py）
  - L2 FFmpeg delogo 角标擦除（watermark_remover.py）
  - 转码标准化（normalizer.py）
  - FastAPI 路由（router.py）

设计原则：与原换色模块完全解耦，仅通过 app.include_router 挂载。
"""
