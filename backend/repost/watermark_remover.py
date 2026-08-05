"""
去水印模块 - L1 + L2 双层策略（v7.0 IOPaint 引擎驱动）

L1: 由 parser 直接走无水印 CDN 源（主力，覆盖 95%+ 场景）
L2: 对仍带硬编码角标水印的视频，使用 IOPaint 深度学习修复引擎擦除

v7.0 核心改进（对比 v6.0 手动 LAMA 加载）：
  - 使用 Sanster/IOPaint (26k+ stars) 作为修复引擎
  - 参考 D-Ogi/WatermarkRemover-AI 项目架构
  - 通过 CLI 子进程调用 `iopaint run` 批量处理帧
  - 消除了 v6.0 中手动加载 LAMA 模型的数据类型 Bug
  - 支持多模型可选（LAMA / MAT / ZITS），默认使用 LAMA
  - 保留 delogo 作为 fallback（当 IOPaint 不可用时）

设计哲学：
  - 使用成熟开源引擎 > 自行维护模型加载
  - 批量修复 > 逐帧修复（iopaint 内部有优化）
  - 渐进式降级：IOPaint LAMA → delogo → 原样输出
"""

import os
import re
import subprocess
import shutil
import tempfile
from typing import Optional, List, Tuple, Callable
from pathlib import Path

import cv2
import numpy as np
import imageio_ffmpeg


# ============================================================
# IOPaint 引擎
# ============================================================

def _get_iopaint_cmd() -> str:
    """获取 iopaint 可执行命令"""
    # 尝试多种方式找到 iopaint
    candidates = [
        "iopaint",  # 系统 PATH
        "python -m iopaint",  # 模块方式
    ]
    for cmd in candidates:
        try:
            r = subprocess.run(
                cmd.split() + ["run", "--help"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=10,
            )
            if r.returncode == 0:
                return cmd
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue

    # 尝试找 scripts 目录
    scripts_paths = [
        os.path.expanduser("~\\AppData\\Roaming\\Python\\Python312\\Scripts\\iopaint.exe"),
        os.path.expanduser("~\\AppData\\Roaming\\Python\\Python311\\Scripts\\iopaint.exe"),
        os.path.expanduser("~\\AppData\\Roaming\\Python\\Python310\\Scripts\\iopaint.exe"),
    ]
    for p in scripts_paths:
        if os.path.exists(p):
            return p

    return "python -m iopaint"  # 默认回退


def _check_iopaint_available() -> bool:
    """检查 IOPaint 是否可用"""
    cmd = _get_iopaint_cmd()
    try:
        r = subprocess.run(
            cmd.split() + ["run", "--help"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        return r.returncode == 0
    except Exception:
        return False


# ============================================================
# FFmpeg 工具函数
# ============================================================
def get_ffmpeg_exe() -> str:
    """获取内置 ffmpeg 可执行文件路径"""
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def get_ffmpeg_version() -> str:
    """获取 ffmpeg 版本号"""
    try:
        exe = get_ffmpeg_exe()
        r = subprocess.run(
            [exe, "-version"], capture_output=True, text=True, timeout=10
        )
        first_line = r.stdout.split("\n")[0] if r.stdout else ""
        m = re.search(r"ffmpeg version (\S+)", first_line)
        return m.group(1) if m else "unknown"
    except Exception:
        return "unknown"


def _get_video_info(video_path: str) -> Optional[dict]:
    """获取视频基本信息"""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return None
    info = {
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "fps": cap.get(cv2.CAP_PROP_FPS),
        "total_frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
    }
    cap.release()
    if info["width"] == 0 or info["height"] == 0 or info["total_frames"] == 0:
        return None
    return info


def _has_audio_stream(video_path: str) -> bool:
    """检查视频是否包含音频流"""
    ffmpeg_exe = get_ffmpeg_exe()
    probe_cmd = [
        ffmpeg_exe, "-i", video_path, "-show_entries", "stream=codec_type",
        "-of", "csv=p=0",
    ]
    try:
        r = subprocess.run(probe_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        return "audio" in r.stdout.decode("utf-8", errors="ignore")
    except Exception:
        return False


# ============================================================
# 水印区域配置
# ============================================================
WATERMARK_REGIONS: dict = {
    "tiktok": [
        # 右下角 logo + @用户名
        (0.65, 0.78, 0.33, 0.20),
    ],
    "douyin": [
        # 右下角抖音 logo
        (0.65, 0.78, 0.33, 0.20),
    ],
    "xiaohongshu": [
        # 左上角 logo
        (0.02, 0.01, 0.25, 0.12),
    ],
    "instagram": [
        # 左上角 logo
        (0.02, 0.01, 0.25, 0.12),
    ],
    "default": [
        # 通用右下角
        (0.65, 0.78, 0.33, 0.20),
    ],
}


def _regions_to_pixels(
    regions: List[Tuple[float, float, float, float]],
    width: int,
    height: int,
) -> List[Tuple[int, int, int, int]]:
    """将比例区域转换为像素坐标"""
    pixel_regions = []
    for xr, yr, wr, hr in regions:
        x = max(0, int(width * xr))
        y = max(0, int(height * yr))
        w = max(4, int(width * wr))
        h = max(4, int(height * hr))
        # 确保不超出边界
        x = min(x, max(0, width - w - 1))
        y = min(y, max(0, height - h - 1))
        w = min(w, width - x)
        h = min(h, height - y)
        pixel_regions.append((x, y, w, h))
    return pixel_regions


def _generate_mask_image(
    width: int,
    height: int,
    pixel_regions: List[Tuple[int, int, int, int]],
    output_path: str,
) -> str:
    """
    生成水印遮罩图像（白色=修复区域，黑色=保留区域）

    IOPaint 的 mask 要求：
      - 与输入图像同尺寸
      - 白色 (255) 区域 = 需要修复的部分
      - 黑色 (0) 区域 = 保留原样
    """
    mask = np.zeros((height, width), dtype=np.uint8)
    for x, y, w, h in pixel_regions:
        # 稍微扩大一点区域，给修复模型更多上下文
        margin = 4
        x1 = max(0, x - margin)
        y1 = max(0, y - margin)
        x2 = min(width, x + w + margin)
        y2 = min(height, y + h + margin)
        mask[y1:y2, x1:x2] = 255

    cv2.imwrite(output_path, mask)
    return output_path


# ============================================================
# IOPaint 视频去水印
# ============================================================
def remove_watermark_iopaint(
    video_path: str,
    output_path: str,
    platform: str = "default",
    regions: Optional[List[Tuple[float, float, float, float]]] = None,
    crf: int = 23,
    device: str = "cpu",
    model: str = "lama",
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict:
    """
    使用 IOPaint 引擎对视频执行 L2 去水印处理（v7.0）

    处理流程：
      1. 检查 IOPaint 是否可用
      2. 使用 ffmpeg 提取所有帧到临时目录
      3. 生成水印遮罩图像
      4. 使用 `iopaint run` 批量修复所有帧
      5. 使用 ffmpeg 重新编码为视频
      6. 清理临时文件

    Args:
        video_path: 输入视频路径
        output_path: 输出视频路径
        platform: 源平台标识
        regions: 自定义水印区域，若提供则覆盖平台预设
        crf: H.264 质量参数（18-28，越低质量越高体积越大，搬运推荐 23-25）
        device: 运行设备 ("cpu" 或 "cuda")
        model: 修复模型 ("lama", "mat", "zits")
        progress_callback: 进度回调函数 (int) -> None

    Returns:
        dict: {status, output_path, method, frames_processed, ...}
    """
    if not os.path.exists(video_path):
        return {"status": "error", "message": f"输入视频不存在: {video_path}"}

    # 1. 检查 IOPaint 是否可用
    if not _check_iopaint_available():
        return {
            "status": "error",
            "message": "IOPaint 不可用，请安装: pip install iopaint",
        }

    if progress_callback:
        progress_callback(5)

    # 2. 获取视频信息
    info = _get_video_info(video_path)
    if info is None:
        return {"status": "error", "message": "无法读取视频信息"}
    width, height = info["width"], info["height"]
    fps = info["fps"]
    total_frames = info["total_frames"]

    # 确保偶数尺寸
    out_width = width if width % 2 == 0 else width - 1
    out_height = height if height % 2 == 0 else height - 1

    if progress_callback:
        progress_callback(10)

    # 3. 计算水印像素区域
    target_regions = (
        regions if regions else WATERMARK_REGIONS.get(platform, WATERMARK_REGIONS["default"])
    )
    pixel_regions = _regions_to_pixels(target_regions, width, height)

    if not pixel_regions:
        return {"status": "success", "output_path": video_path, "frames_processed": 0, "method": "iopaint"}

    # 4. 创建临时目录
    temp_dir = tempfile.mkdtemp(prefix="iopaint_watermark_")
    frames_dir = os.path.join(temp_dir, "frames")
    inpainted_dir = os.path.join(temp_dir, "inpainted")
    os.makedirs(frames_dir, exist_ok=True)
    os.makedirs(inpainted_dir, exist_ok=True)

    try:
        # 5. 使用 ffmpeg 提取所有帧为 PNG
        if progress_callback:
            progress_callback(15)

        ffmpeg_exe = get_ffmpeg_exe()
        extract_cmd = [
            ffmpeg_exe, "-y",
            "-i", video_path,
            "-qscale:v", "1",
            "-pix_fmt", "yuv420p",
            os.path.join(frames_dir, "%08d.png"),
        ]
        print(f"[watermark_remover] 提取帧到: {frames_dir}", flush=True)
        res = subprocess.run(
            extract_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300
        )
        if res.returncode != 0:
            raise RuntimeError(f"帧提取失败: {res.stderr.decode('utf-8', errors='ignore')[-300:]}")

        # 获取帧文件列表
        frame_files = sorted(
            [f for f in os.listdir(frames_dir) if f.endswith(".png")]
        )
        actual_frames = len(frame_files)
        if actual_frames == 0:
            raise RuntimeError("未提取到任何帧")

        print(
            f"[watermark_remover] 共 {actual_frames} 帧，"
            f"水印区域={pixel_regions}, model={model}",
            flush=True,
        )

        if progress_callback:
            progress_callback(25)

        # 6. 生成水印遮罩图像
        mask_path = os.path.join(temp_dir, "mask.png")
        _generate_mask_image(width, height, pixel_regions, mask_path)
        print(f"[watermark_remover] 生成遮罩: {mask_path}", flush=True)

        if progress_callback:
            progress_callback(30)

        # 7. 使用 IOPaint 批量修复所有帧
        iopaint_cmd = _get_iopaint_cmd()
        # 构造完整命令
        run_cmd = (
            f'{iopaint_cmd} run --model={model} --device={device} '
            f'--image="{frames_dir}" --mask="{mask_path}" --output="{inpainted_dir}"'
        )
        print(f"[watermark_remover] 启动 IOPaint 批量修复: {run_cmd}", flush=True)

        # 使用 shell=True 确保命令解析正确
        res = subprocess.run(
            run_cmd,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=3600,  # 1小时超时，视频越长越久
        )

        if res.returncode != 0:
            err = res.stderr.decode("utf-8", errors="ignore")[-500:]
            raise RuntimeError(f"IOPaint 修复失败: {err}")

        print(f"[watermark_remover] IOPaint 批量修复完成", flush=True)

        if progress_callback:
            progress_callback(75)

        # 8. 检查修复后的帧文件
        # IOPaint 输出文件名可能与输入相同
        inpainted_files = sorted(
            [f for f in os.listdir(inpainted_dir) if f.endswith(".png") or f.endswith(".jpg")]
        )
        if len(inpainted_files) == 0:
            raise RuntimeError("IOPaint 未输出任何修复后的帧")

        # 如果 IOPaint 输出的文件名与输入不同，建立映射
        # 通常 IOPaint 保持原文件名
        iopaint_output_dir = inpainted_dir

        if progress_callback:
            progress_callback(80)

        # 9. 使用 ffmpeg 重新编码为视频
        has_audio = _has_audio_stream(video_path)

        if has_audio:
            reencode_cmd = [
                ffmpeg_exe, "-y",
                "-framerate", str(fps),
                "-i", os.path.join(iopaint_output_dir, "%08d.png"),
                "-i", video_path,
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", str(crf),
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k",
                "-map", "0:v:0",
                "-map", "1:a:0?",
                "-shortest",
                "-movflags", "+faststart",
                output_path,
            ]
            print(f"[watermark_remover] 重新编码（含音频）...", flush=True)
        else:
            reencode_cmd = [
                ffmpeg_exe, "-y",
                "-framerate", str(fps),
                "-i", os.path.join(iopaint_output_dir, "%08d.png"),
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", str(crf),
                "-pix_fmt", "yuv420p",
                "-vf", f"scale={out_width}:{out_height}:force_original_aspect_ratio=decrease,pad={out_width}:{out_height}:(ow-iw)/2:(oh-ih)/2",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart",
                output_path,
            ]
            print(f"[watermark_remover] 重新编码（无音频）...", flush=True)

        res = subprocess.run(
            reencode_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600
        )
        if res.returncode != 0 or not os.path.exists(output_path):
            err = res.stderr.decode("utf-8", errors="ignore")[-500:]
            return {"status": "error", "message": f"重新编码失败: {err}"}

        if progress_callback:
            progress_callback(95)

        # 验证输出
        out_size = os.path.getsize(output_path)
        print(
            f"[watermark_remover] IOPaint 去水印完成: {output_path} ({out_size / 1024:.1f}KB)",
            flush=True,
        )

        return {
            "status": "success",
            "output_path": output_path,
            "method": f"iopaint_{model}",
            "frames_processed": actual_frames,
            "regions_applied": len(pixel_regions),
            "regions_pixels": pixel_regions,
            "output_size_kb": round(out_size / 1024, 1),
        }

    except subprocess.TimeoutExpired:
        return {"status": "error", "message": "处理超时"}
    except Exception as e:
        return {"status": "error", "message": f"处理失败: {str(e)}"}
    finally:
        # 清理临时目录
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass


# ============================================================
# delogo 传统方法（保留作为 fallback）
# ============================================================
def _build_delogo_filter_chain(
    pixel_regions: List[Tuple[int, int, int, int]],
    width: int,
    height: int,
) -> str:
    """
    构建纯 delogo 滤镜链（v5.1）。

    不使用任何模糊滤镜，仅靠 delogo 的插值修复能力。
    双 pass 策略：
      - 第一遍：扩大 4px 粗擦，确保覆盖水印边缘过渡区域
      - 第二遍：精确区域精修，消除残留

    delogo 的工作原理：
      从周围的像素取色，通过插值算法填充 logo 区域。
      所以区域越小、周围可用像素越多，修复效果越自然。
    """
    if not pixel_regions:
        return ""

    # delogo 距边缘至少保留 2px 供插值参考
    margin = 2

    # 单区域
    if len(pixel_regions) == 1:
        x, y, w, h = pixel_regions[0]
        # 第一遍：扩大 4px 粗擦
        dx1 = max(margin, x - 2)
        dy1 = max(margin, y - 2)
        dw1 = min(w + 4, width - dx1 - margin)
        dh1 = min(h + 4, height - dy1 - margin)

        # 第二遍：精确区域精修
        dx2 = max(margin, x)
        dy2 = max(margin, y)
        dw2 = min(w, width - dx2 - margin)
        dh2 = min(h, height - dy2 - margin)

        if dw1 < 4 or dh1 < 4 or dw2 < 4 or dh2 < 4:
            # 区域太小，单 pass 即可
            dx = max(margin, x)
            dy = max(margin, y)
            dw = min(w, width - dx - margin)
            dh = min(h, height - dy - margin)
            if dw >= 4 and dh >= 4:
                return f"delogo=x={dx}:y={dy}:w={dw}:h={dh}:show=0"
            return ""

        return (
            f"delogo=x={dx1}:y={dy1}:w={dw1}:h={dh1}:show=0,"
            f"delogo=x={dx2}:y={dy2}:w={dw2}:h={dh2}:show=0"
        )

    # 多区域：串联处理
    parts = []
    for i, (x, y, w, h) in enumerate(pixel_regions):
        dx1 = max(margin, x - 2)
        dy1 = max(margin, y - 2)
        dw1 = min(w + 4, width - dx1 - margin)
        dh1 = min(h + 4, height - dy1 - margin)

        dx2 = max(margin, x)
        dy2 = max(margin, y)
        dw2 = min(w, width - dx2 - margin)
        dh2 = min(h, height - dy2 - margin)

        if dw1 < 4 or dh1 < 4 or dw2 < 4 or dh2 < 4:
            dx = max(margin, x)
            dy = max(margin, y)
            dw = min(w, width - dx - margin)
            dh = min(h, height - dy - margin)
            if dw >= 4 and dh >= 4:
                parts.append(f"delogo=x={dx}:y={dy}:w={dw}:h={dh}:show=0")
        else:
            parts.append(
                f"delogo=x={dx1}:y={dy1}:w={dw1}:h={dh1}:show=0,"
                f"delogo=x={dx2}:y={dy2}:w={dw2}:h={dh2}:show=0"
            )

    return ",".join(parts)


# ============================================================
# 统一入口
# ============================================================
def remove_watermark(
    video_path: str,
    output_path: str,
    platform: str = "default",
    regions: Optional[List[Tuple[float, float, float, float]]] = None,
    crf: int = 23,
    method: str = "auto",
    device: str = "cpu",
    model: str = "lama",
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict:
    """
    对视频执行 L2 去水印处理（v7.0 IOPaint 引擎驱动）

    策略：
      - method="auto": 优先尝试 IOPaint（深度学习），失败则降级到 delogo
      - method="iopaint": 强制使用 IOPaint
      - method="delogo": 强制使用 delogo（v5.1 纯插值）

    Args:
        video_path: 输入视频路径
        output_path: 输出视频路径
        platform: 源平台标识
        regions: 自定义水印区域，若提供则覆盖平台预设
        crf: H.264 质量参数（18-28）
        method: 方法选择 ("auto", "iopaint", "delogo")
        device: IOPaint 运行设备 ("cpu" 或 "cuda")
        model: 修复模型 ("lama", "mat", "zits")
        progress_callback: 进度回调函数 (int) -> None

    Returns:
        dict: {status, output_path, method_used, ...}
    """
    if not os.path.exists(video_path):
        return {"status": "error", "message": f"输入视频不存在: {video_path}"}

    target_regions = regions if regions else WATERMARK_REGIONS.get(
        platform, WATERMARK_REGIONS["default"]
    )

    if method == "delogo":
        return _remove_watermark_delogo(
            video_path, output_path, target_regions, crf, progress_callback
        )

    if method == "iopaint":
        return remove_watermark_iopaint(
            video_path, output_path, platform, regions, crf, device, model, progress_callback
        )

    # method == "auto": 优先 IOPaint，失败降级
    result = remove_watermark_iopaint(
        video_path, output_path, platform, regions, crf, device, model, progress_callback
    )
    if result.get("status") == "success":
        result["method_used"] = f"iopaint_{model}"
        return result

    # IOPaint 失败，降级到 delogo
    print(f"[watermark_remover] IOPaint 失败，降级到 delogo: {result.get('message')}", flush=True)
    delogo_result = _remove_watermark_delogo(
        video_path, output_path, target_regions, crf, progress_callback
    )
    if delogo_result.get("status") == "success":
        delogo_result["method_used"] = "delogo_fallback"
    return delogo_result


def _remove_watermark_delogo(
    video_path: str,
    output_path: str,
    target_regions: List[Tuple[float, float, float, float]],
    crf: int = 23,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict:
    """v5.1 纯 delogo 去水印（内部函数）"""
    if progress_callback:
        progress_callback(10)

    # 获取视频分辨率
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return {"status": "error", "message": "无法打开视频文件"}
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()

    if width == 0 or height == 0:
        return {"status": "error", "message": "无法读取视频分辨率"}

    if width % 2 != 0:
        width -= 1
    if height % 2 != 0:
        height -= 1

    # 计算像素坐标
    pixel_regions = _regions_to_pixels(target_regions, width, height)

    if not pixel_regions:
        return {"status": "success", "output_path": video_path, "regions_applied": 0}

    if progress_callback:
        progress_callback(20)

    # 构建纯 delogo 滤镜链
    vf_filter = _build_delogo_filter_chain(pixel_regions, width, height)

    if not vf_filter:
        return {"status": "success", "output_path": video_path, "regions_applied": 0}

    if progress_callback:
        progress_callback(30)

    ffmpeg_exe = get_ffmpeg_exe()
    ffmpeg_version = get_ffmpeg_version()
    print(f"[watermark_remover] ffmpeg {ffmpeg_version}, method=delogo_v5.1", flush=True)
    print(f"[watermark_remover] filter: {vf_filter[:200]}...", flush=True)
    print(f"[watermark_remover] regions: {pixel_regions}", flush=True)

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i", video_path,
        "-vf", vf_filter,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", str(crf),
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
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
            err = res.stderr.decode("utf-8", errors="ignore")[-500:]
            return {"status": "error", "message": f"FFmpeg 处理失败: {err}"}
    except subprocess.TimeoutExpired:
        return {"status": "error", "message": "FFmpeg 处理超时"}

    if progress_callback:
        progress_callback(100)

    return {
        "status": "success",
        "output_path": output_path,
        "regions_applied": len(target_regions),
        "method": "delogo_v5.1",
        "regions_pixels": pixel_regions,
    }