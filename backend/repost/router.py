"""
搬运去水印模块 - FastAPI 路由层

P0 核心功能：链接解析下载 + 自动去水印 + 转码标准化 + 一键保存
所有路由前缀 /api/repost，与原换色路由 /api/* 完全隔离。
任务状态独立维护，不触碰原 app.py 的 TASKS 字典。
"""
import os
import time
import uuid
import shutil
import threading
from typing import Optional

from fastapi import APIRouter, HTTPException, UploadFile, File
from pydantic import BaseModel

from .parser import parse_and_download, is_supported_video_url
from .watermark_remover import remove_watermark
from .normalizer import normalize


router = APIRouter(prefix='/api/repost', tags=['repost'])

# 搬运任务状态内存缓存（与原 app.py 的 TASKS 解耦，独立管理）
REPOST_TASKS: dict = {}


class ParseRequest(BaseModel):
    url: str
    # 是否优先下载带水印版本（用于测试 L2 去水印效果）
    prefer_watermarked: bool = False


class StartRequest(BaseModel):
    task_id: str
    # 去水印强度:
    #   'off'   - 关闭 L2，仅用 L1 无水印源
    #   'auto'  - 智能（仅对疑似有水印平台执行 L2）
    #   'force' - 强制 L2
    watermark_mode: str = 'auto'
    # 是否执行转码标准化
    do_normalize: bool = True
    # 目标尺寸（0=保持原宽高，强制偶数对齐），仅在 do_normalize=True 时生效
    target_width: int = 0
    target_height: int = 0


@router.post('/parse')
async def parse_url(req: ParseRequest):
    """解析链接并下载无水印源视频（L1 策略）"""
    if not req.url or not req.url.startswith('http'):
        raise HTTPException(status_code=400, detail='请输入有效的 HTTP/HTTPS 链接')
    if not is_supported_video_url(req.url):
        raise HTTPException(
            status_code=400,
            detail='不支持的链接格式。请粘贴 TikTok / 抖音 / 小红书 / Instagram / YouTube 的短视频链接。'
        )

    res = parse_and_download(req.url, _storage_dir(), req.prefer_watermarked)
    if res.get('status') != 'success':
        raise HTTPException(status_code=400, detail=res.get('message', '解析失败'))

    task_id = res['task_id']
    video_filename = os.path.basename(res['video_path'])

    REPOST_TASKS[task_id] = {
        'task_id': task_id,
        'title': res.get('title', f'repost_{task_id}'),
        'platform': res.get('platform', 'unknown'),
        'duration': res.get('duration', 0),
        'width': res.get('width', 0),
        'height': res.get('height', 0),
        'uploader': res.get('uploader', ''),
        'thumbnail': res.get('thumbnail', ''),
        'has_watermark_risk': res.get('has_watermark_risk', False),
        'source_video': res['video_path'],
        'status': 'ready',
        'progress': 0,
        'result_video': None,
        'error': None,
    }

    return {
        'status': 'success',
        'task_id': task_id,
        'title': REPOST_TASKS[task_id]['title'],
        'platform': REPOST_TASKS[task_id]['platform'],
        'duration': REPOST_TASKS[task_id]['duration'],
        'width': REPOST_TASKS[task_id]['width'],
        'height': REPOST_TASKS[task_id]['height'],
        'uploader': REPOST_TASKS[task_id]['uploader'],
        'thumbnail': REPOST_TASKS[task_id]['thumbnail'],
        'has_watermark_risk': REPOST_TASKS[task_id]['has_watermark_risk'],
        'preview_url': f'/storage/{video_filename}',
    }


@router.post('/upload')
async def upload_file(file: UploadFile = File(...)):
    """
    本地视频上传兜底入口

    当 TikTok/抖音链接解析被反爬拦截时，用户可自行下载视频后上传，
    同样进入 L1+L2 去水印与转码流水线。
    上传的视频默认标记为 has_watermark_risk=True，
    这样"智能模式"会自动触发 L2 delogo 擦除。
    """
    if not file or not file.filename:
        raise HTTPException(status_code=400, detail='未收到上传文件')

    task_id = str(uuid.uuid4())[:8]
    timestamp = int(time.time())
    ext = file.filename.split('.')[-1] if '.' in file.filename else 'mp4'
    # 仅允许视频格式
    if ext.lower() not in ('mp4', 'mov', 'avi', 'mkv', 'webm', 'flv'):
        ext = 'mp4'

    video_filename = f'repost_upload_{task_id}_{timestamp}.{ext}'
    video_path = os.path.join(_storage_dir(), video_filename)

    try:
        content = await file.read()
        with open(video_path, 'wb') as f:
            f.write(content)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f'文件保存失败: {str(e)}')

    REPOST_TASKS[task_id] = {
        'task_id': task_id,
        'title': file.filename,
        'platform': 'upload',  # 本地上传标记
        'duration': 0,
        'width': 0,
        'height': 0,
        'uploader': '本地上传',
        'thumbnail': '',
        # 上传的视频无法预判水印，默认走 L2（智能模式也会触发）
        'has_watermark_risk': True,
        'source_video': video_path,
        'status': 'ready',
        'progress': 0,
        'result_video': None,
        'error': None,
    }

    return {
        'status': 'success',
        'task_id': task_id,
        'title': file.filename,
        'platform': 'upload',
        'duration': 0,
        'width': 0,
        'height': 0,
        'uploader': '本地上传',
        'thumbnail': '',
        'has_watermark_risk': True,
        'preview_url': f'/storage/{video_filename}',
    }


@router.post('/start')
async def start_repost(req: StartRequest):
    """启动搬运去水印任务（L1 + L2 + 转码流水线）"""
    if req.task_id not in REPOST_TASKS:
        raise HTTPException(status_code=404, detail='无效任务 ID，请先解析链接')

    task = REPOST_TASKS[req.task_id]
    if task['status'] == 'processing':
        raise HTTPException(status_code=400, detail='该任务正在处理中，请稍候')

    thread = threading.Thread(
        target=_run_repost_pipeline,
        args=(req.task_id, req.watermark_mode, req.do_normalize,
              req.target_width, req.target_height),
        daemon=True,
    )
    thread.start()
    return {'status': 'started', 'task_id': req.task_id}


@router.get('/status/{task_id}')
async def get_status(task_id: str):
    """查询任务进度"""
    if task_id not in REPOST_TASKS:
        raise HTTPException(status_code=404, detail='不存在的任务记录')
    return REPOST_TASKS[task_id]


@router.get('/result/{task_id}')
async def get_result(task_id: str):
    """获取结果文件元信息（前端通过 /storage/ 直接下载）"""
    if task_id not in REPOST_TASKS:
        raise HTTPException(status_code=404, detail='不存在的任务记录')
    task = REPOST_TASKS[task_id]
    if task['status'] != 'completed' or not task['result_video']:
        raise HTTPException(status_code=400, detail='任务尚未完成或无结果文件')
    return {
        'status': 'success',
        'task_id': task_id,
        'result_url': task['result_video'],
        'title': task['title'],
    }


@router.get('/debug/regions/{task_id}')
async def debug_regions(task_id: str):
    """
    调试接口：导出源视频右下角水印区域截图

    用于精确定位 TikTok/抖音水印位置，辅助校准 delogo 坐标。
    访问 /api/repost/debug/regions/{task_id} 返回一张 PNG 截图。
    """
    if task_id not in REPOST_TASKS:
        raise HTTPException(status_code=404, detail='不存在的任务记录')
    task = REPOST_TASKS[task_id]
    source_video = task.get('source_video')
    if not source_video or not os.path.exists(source_video):
        raise HTTPException(status_code=400, detail='源视频文件不存在')

    import subprocess
    import imageio_ffmpeg
    try:
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ffmpeg_exe = 'ffmpeg'

    # 截取视频第 1 秒画面，导出为 PNG
    debug_filename = f'repost_debug_{task_id}.png'
    debug_path = os.path.join(_storage_dir(), debug_filename)
    cmd = [ffmpeg_exe, '-y', '-ss', '1', '-i', source_video, '-vframes', '1', debug_path]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if res.returncode != 0 or not os.path.exists(debug_path):
            err = res.stderr.decode('utf-8', errors='ignore')[-300:]
            raise HTTPException(status_code=500, detail=f'截图生成失败: {err}')
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail='截图生成超时')

    return {
        'status': 'success',
        'task_id': task_id,
        'debug_image_url': f'/storage/{debug_filename}',
        'regions': task.get('platform', 'unknown'),
        'message': '截图已生成，请查看右下角/右上角水印位置，便于校准坐标'
    }


# ------------------------------------------------------------------
# 后台流水线
# ------------------------------------------------------------------

def _run_repost_pipeline(
    task_id: str,
    watermark_mode: str,
    do_normalize: bool,
    target_width: int,
    target_height: int,
):
    """搬运去水印主流水线（后台线程执行）"""
    task = REPOST_TASKS.get(task_id)
    if not task:
        return

    task['status'] = 'processing'
    task['progress'] = 5
    task['error'] = None

    source_video = task['source_video']
    platform = task['platform']

    try:
        # 判断是否需要执行 L2 去水印
        need_l2 = False
        if watermark_mode == 'force':
            need_l2 = True
        elif watermark_mode == 'auto' and task.get('has_watermark_risk', False):
            need_l2 = True

        current_input = source_video

        if need_l2:
            task['progress'] = 15
            l2_output = _tmp_path(task_id, 'l2_nowm')
            res = remove_watermark(
                video_path=current_input,
                output_path=l2_output,
                platform=platform,
                progress_callback=lambda p: task.__setitem__('progress', p),
            )
            if res.get('status') == 'success':
                current_input = res['output_path']
            else:
                # L2 失败不致命，回退到 L1 结果继续转码
                task['error'] = f'L2 去水印跳过: {res.get("message", "")}'

        task['progress'] = 60

        # 转码标准化
        if do_normalize:
            norm_output = _tmp_path(task_id, 'final')
            res = normalize(
                input_path=current_input,
                output_path=norm_output,
                target_width=target_width,
                target_height=target_height,
                progress_callback=lambda p: task.__setitem__('progress', p),
            )
            if res.get('status') == 'success':
                final_path = res['output_path']
            else:
                raise RuntimeError(res.get('message', '转码失败'))
        else:
            # 不转码则直接复制 L1/L2 结果为最终文件
            final_path = _tmp_path(task_id, 'final')
            shutil.copy2(current_input, final_path)

        task['progress'] = 100
        task['status'] = 'completed'
        final_filename = os.path.basename(final_path)
        task['result_video'] = f'/storage/{final_filename}'
        task['result_path'] = final_path

    except Exception as e:
        task['status'] = 'error'
        task['error'] = f'搬运流水线异常: {str(e)}'


# ------------------------------------------------------------------
# 工具函数
# ------------------------------------------------------------------

def _storage_dir() -> str:
    """获取/创建搬运结果存储目录（复用 app.py 的 storage 目录）"""
    # router.py 在 backend/repost/ 下，向上三层到项目根目录
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    storage = os.path.join(base, 'storage')
    os.makedirs(storage, exist_ok=True)
    return storage


def _tmp_path(task_id: str, tag: str) -> str:
    """生成带时间戳的输出文件路径"""
    ts = int(time.time())
    return os.path.join(_storage_dir(), f'repost_{tag}_{task_id}_{ts}.mp4')
