"""
去水印模块 - L1 + L2 双层策略

L1: 由 parser 直接走无水印 CDN 源（主力，覆盖 95%+ 场景）
L2: 对仍带硬编码角标水印的视频，使用 FFmpeg delogo 擦除右下角主 logo

设计原则：
  - L1 (tikwm API) 是主力路径，优先确保其稳定性
  - L2 只处理右下角 TikTok 主 logo（最影响搬运的那个）
  - 右上角用户名 + 左下角分享水印不影响搬运，L2 不处理
  - delogo 区域尽量小，减少插值 artifacts
"""
import os
import subprocess
from typing import Optional, List, Tuple

import cv2
import imageio_ffmpeg


def get_ffmpeg_exe() -> str:
    """获取内置 ffmpeg 可执行文件路径"""
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return 'ffmpeg'


# 各平台水印区域（按视频宽高比例）
# L2 只处理最主要的那个水印（通常是右下角 logo）
# 区域尽量小，只覆盖 logo 图标本身，减少 delogo 插值 artifacts
WATERMARK_REGIONS: dict = {
    'tiktok': [
        # 右下角 TikTok 主 logo（只覆盖音符图标 + "TikTok" 文字）
        # 不覆盖 @用户名，区域尽量小
        (0.80, 0.90, 0.18, 0.06),
    ],
    'douyin': [
        # 右下角抖音 logo
        (0.82, 0.90, 0.16, 0.06),
    ],
    'xiaohongshu': [
        (0.80, 0.04, 0.18, 0.06),
    ],
    'instagram': [
        (0.80, 0.04, 0.18, 0.06),
    ],
    'default': [
        (0.80, 0.90, 0.18, 0.06),
    ],
}


def remove_watermark(
    video_path: str,
    output_path: str,
    platform: str = 'default',
    regions: Optional[List[Tuple[float, float, float, float]]] = None,
    progress_callback=None,
) -> dict:
    """
    对视频执行 L2 去水印处理（FFmpeg delogo）

    Args:
        video_path: 输入视频路径
        output_path: 输出视频路径
        platform: 源平台标识
        regions: 自定义水印区域，若提供则覆盖平台预设
        progress_callback: 进度回调函数 (int) -> None

    Returns:
        dict: {status, output_path, regions_applied, method}
    """
    if not os.path.exists(video_path):
        return {'status': 'error', 'message': f'输入视频不存在: {video_path}'}

    target_regions = regions if regions else WATERMARK_REGIONS.get(
        platform, WATERMARK_REGIONS['default']
    )

    if progress_callback:
        progress_callback(10)

    # 获取视频分辨率
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return {'status': 'error', 'message': '无法打开视频文件'}

    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()

    if width == 0 or height == 0:
        return {'status': 'error', 'message': '无法读取视频分辨率'}

    # 确保偶数尺寸
    if width % 2 != 0:
        width -= 1
    if height % 2 != 0:
        height -= 1

    # 计算像素坐标
    pixel_regions = []
    for (xr, yr, wr, hr) in target_regions:
        x = max(0, int(width * xr))
        y = max(0, int(height * yr))
        w = max(1, int(width * wr))
        h = max(1, int(height * hr))
        x = min(x, max(0, width - w - 1))
        y = min(y, max(0, height - h - 1))
        pixel_regions.append((x, y, w, h))

    if not pixel_regions:
        return {'status': 'success', 'output_path': video_path, 'regions_applied': 0}

    if progress_callback:
        progress_callback(20)

    # 构建 delogo 滤镜（不用 band 参数，兼容老版本 ffmpeg）
    delogo_parts = []
    for (x, y, w, h) in pixel_regions:
        delogo_parts.append(f'delogo=x={x}:y={y}:w={w}:h={h}:show=0')
    vf_filter = ','.join(delogo_parts)

    if progress_callback:
        progress_callback(30)

    # FFmpeg 处理
    ffmpeg_exe = get_ffmpeg_exe()
    cmd = [
        ffmpeg_exe, '-y',
        '-i', video_path,
        '-vf', vf_filter,
        '-c:v', 'libx264', '-preset', 'medium', '-crf', '20',
        '-c:a', 'aac', '-b:a', '128k',
        '-movflags', '+faststart',
        output_path,
    ]

    if progress_callback:
        progress_callback(40)

    try:
        if progress_callback:
            progress_callback(50)
        res = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180
        )
        if progress_callback:
            progress_callback(90)

        if res.returncode != 0 or not os.path.exists(output_path):
            err = res.stderr.decode('utf-8', errors='ignore')[-500:]
            return {'status': 'error', 'message': f'FFmpeg 处理失败: {err}'}
    except subprocess.TimeoutExpired:
        return {'status': 'error', 'message': 'FFmpeg 处理超时'}

    if progress_callback:
        progress_callback(100)

    return {
        'status': 'success',
        'output_path': output_path,
        'regions_applied': len(target_regions),
        'method': 'delogo',
        'regions_pixels': pixel_regions,
    }
