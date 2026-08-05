"""
视频转码标准化模块

统一输出 MP4 H.264 + AAC，确保播放兼容性与搬运规范。
强制偶数尺寸对齐，规避 H.264 编码 "width not divisible by 2" 报错。
"""
import os
import re
import subprocess

import imageio_ffmpeg


def get_ffmpeg_exe() -> str:
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return 'ffmpeg'


def normalize(
    input_path: str,
    output_path: str,
    target_width: int = 0,   # 0 表示保持原宽（偶数对齐）
    target_height: int = 0,
    crf: int = 23,
    progress_callback=None,
) -> dict:
    """
    将视频转码为标准 MP4 H.264 + AAC 格式

    Args:
        input_path: 输入视频
        output_path: 输出视频
        target_width: 目标宽度（0=保持原宽，强制偶数对齐）
        target_height: 目标高度（0=保持原高，强制偶数对齐）
        crf: H.264 质量参数（18-28，越低质量越高体积越大，搬运推荐 23-25）
        progress_callback: 进度回调

    Returns:
        dict: {status, output_path, width, height}
    """
    if not os.path.exists(input_path):
        return {'status': 'error', 'message': f'输入文件不存在: {input_path}'}

    ffmpeg_exe = get_ffmpeg_exe()

    # 尺寸滤镜：强制偶数对齐，避免 H.264 编码报错
    if target_width > 0 and target_height > 0:
        # 显式指定尺寸时，强制偶数
        tw = target_width if target_width % 2 == 0 else target_width + 1
        th = target_height if target_height % 2 == 0 else target_height + 1
        vf = f'scale={tw}:{th}:flags=lanczos'
    else:
        # 保持原分辨率，但强制偶数：-2 表示自动对齐到最近的偶数
        vf = 'scale=trunc(iw/2)*2:trunc(ih/2)*2'

    cmd = [
        ffmpeg_exe, '-y',
        '-i', input_path,
        '-vf', vf,
        '-c:v', 'libx264', '-preset', 'medium', '-crf', str(crf),
        '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '192k',
        '-movflags', '+faststart',
        output_path,
    ]

    try:
        if progress_callback:
            progress_callback(70)
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0 or not os.path.exists(output_path):
            err = res.stderr.decode('utf-8', errors='ignore')[-500:]
            return {'status': 'error', 'message': f'转码失败: {err}'}
        if progress_callback:
            progress_callback(95)

        w, h = _probe_resolution(ffmpeg_exe, output_path)
        return {
            'status': 'success',
            'output_path': output_path,
            'width': w,
            'height': h,
        }
    except Exception as e:
        return {'status': 'error', 'message': f'转码异常: {str(e)}'}


def _probe_resolution(ffmpeg_exe: str, video_path: str):
    """从 ffmpeg stderr 解析分辨率"""
    cmd = [ffmpeg_exe, '-i', video_path]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        err = res.stderr.decode('utf-8', errors='ignore')
        m = re.search(r'(\d{2,5})x(\d{2,5})', err)
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:
        pass
    return 0, 0
