"""
批量下载管理器 - 并发队列 + 进度追踪

功能：
  - 线程池并发下载（默认 3 路）
  - 每个视频独立走 L1 下载 → L2 去水印 → 转码管线
  - 实时进度回调，供 SSE 推送
  - 部分失败不影响其他视频
"""
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Any, List, Optional

from .parser import parse_and_download
from .watermark_remover import remove_watermark
from .normalizer import normalize


def run_batch_download(
    task: Dict[str, Any],
    storage_dir: str,
    progress_callback=None,
):
    """
    执行批量下载任务（在后台线程中运行）

    Args:
        task: 批量任务字典（会被原地修改状态）
        storage_dir: 存储目录
        progress_callback: 整体进度回调 (int) -> None
    """
    task['status'] = 'downloading'
    task['started_at'] = time.time()

    videos = task.get('videos', [])
    total = len(videos)
    if total == 0:
        task['status'] = 'error'
        task['error'] = '没有需要下载的视频'
        return

    # 标记所有视频为 pending
    for v in videos:
        v['status'] = 'pending'
        v['progress'] = 0
        v['source_path'] = None
        v['result_path'] = None
        v['result_url'] = None
        v['error'] = None

    if progress_callback:
        progress_callback(0)

    # 线程池并发下载（3 路，避免过度并发被限流）
    max_workers = min(3, total)
    completed_count = 0
    error_count = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_video = {}
        for v in videos:
            future = executor.submit(
                _download_single_video,
                v,
                storage_dir,
                task.get('watermark_mode', 'auto'),
                task.get('do_normalize', True),
                task.get('target_width', 0),
                task.get('target_height', 0),
            )
            future_to_video[future] = v

        for future in as_completed(future_to_video):
            v = future_to_video[future]
            try:
                result = future.result()
                if result.get('status') == 'success':
                    v['status'] = 'completed'
                    v['progress'] = 100
                    v['result_path'] = result.get('output_path')
                    v['result_url'] = result.get('result_url')
                    completed_count += 1
                else:
                    v['status'] = 'error'
                    v['error'] = result.get('message', '下载失败')
                    error_count += 1
            except Exception as e:
                v['status'] = 'error'
                v['error'] = f'处理异常: {str(e)}'
                error_count += 1

            # 更新整体进度
            task['completed_count'] = completed_count
            task['error_count'] = error_count
            overall = int((completed_count + error_count) / total * 100)
            task['progress'] = overall
            if progress_callback:
                progress_callback(overall)

    # 最终状态判定
    if completed_count == total:
        task['status'] = 'completed'
    elif completed_count > 0:
        task['status'] = 'partial'
    else:
        task['status'] = 'error'
        task['error'] = '所有视频下载失败'

    task['finished_at'] = time.time()


def _download_single_video(
    video: Dict[str, Any],
    storage_dir: str,
    watermark_mode: str,
    do_normalize: bool,
    target_width: int,
    target_height: int,
) -> Dict[str, Any]:
    """
    下载单个视频（L1 解析下载 → L2 去水印 → 转码）

    Args:
        video: 视频信息字典（含 url, title 等）

    Returns:
        dict: {status, output_path, result_url, message}
    """
    url = video.get('url')
    video_id = video.get('id', '')
    title = video.get('title', f'tiktok_{video_id}')

    if not url:
        return {'status': 'error', 'message': '视频 URL 为空'}

    video['status'] = 'downloading'
    video['progress'] = 5

    try:
        # 步骤 1: L1 解析下载源视频
        # 如果 url 已经是直链（http 开头且非 tiktok.com），parse_and_download 会走 yt-dlp
        parse_res = parse_and_download(url, storage_dir, prefer_watermarked=False)
        if parse_res.get('status') != 'success':
            return {'status': 'error', 'message': f"L1 下载失败: {parse_res.get('message', '')}"}

        source_path = parse_res['video_path']
        video['source_path'] = source_path
        video['progress'] = 40

        # 更新视频信息（tikwm 搜索结果可能缺字段，用解析结果补全）
        if parse_res.get('title'):
            video['title'] = parse_res['title'][:200]
        if parse_res.get('duration'):
            video['duration'] = parse_res['duration']

        # 步骤 2: 判断是否需要 L2 去水印
        platform = parse_res.get('platform', 'unknown')
        has_watermark_risk = parse_res.get('has_watermark_risk', False)

        need_l2 = False
        if watermark_mode == 'force':
            need_l2 = True
        elif watermark_mode == 'auto' and has_watermark_risk:
            need_l2 = True

        current_input = source_path

        if need_l2:
            video['progress'] = 50
            l2_output = os.path.join(
                storage_dir,
                f'batch_l2_{video_id}_{int(time.time())}.mp4'
            )
            l2_res = remove_watermark(
                video_path=current_input,
                output_path=l2_output,
                platform=platform,
                progress_callback=lambda p: video.__setitem__('progress', p),
            )
            if l2_res.get('status') == 'success':
                current_input = l2_res['output_path']
            # L2 失败不致命，回退到 L1 结果继续转码

        video['progress'] = 70

        # 步骤 3: 转码标准化
        if do_normalize:
            norm_output = os.path.join(
                storage_dir,
                f'batch_final_{video_id}_{int(time.time())}.mp4'
            )
            norm_res = normalize(
                input_path=current_input,
                output_path=norm_output,
                target_width=target_width,
                target_height=target_height,
                progress_callback=lambda p: video.__setitem__('progress', p),
            )
            if norm_res.get('status') == 'success':
                final_path = norm_res['output_path']
            else:
                return {'status': 'error', 'message': f"转码失败: {norm_res.get('message', '')}"}
        else:
            # 不转码，直接复制 L1/L2 结果
            final_path = os.path.join(
                storage_dir,
                f'batch_final_{video_id}_{int(time.time())}.mp4'
            )
            import shutil
            shutil.copy2(current_input, final_path)

        video['progress'] = 100

        final_filename = os.path.basename(final_path)
        return {
            'status': 'success',
            'output_path': final_path,
            'result_url': f'/storage/{final_filename}',
        }

    except Exception as e:
        return {'status': 'error', 'message': f'处理异常: {str(e)}'}


def create_zip_export(
    task: Dict[str, Any],
    export_path: str,
    progress_callback=None,
) -> Dict[str, Any]:
    """
    将批量任务中已完成的视频打包成 ZIP

    Args:
        task: 批量任务字典
        export_path: ZIP 输出路径
        progress_callback: 进度回调 (int) -> None

    Returns:
        dict: {status, output_path, file_count, message}
    """
    import zipfile

    videos = task.get('videos', [])
    completed = [v for v in videos if v.get('status') == 'completed' and v.get('result_path')]

    if not completed:
        return {'status': 'error', 'message': '没有可导出的已完成视频'}

    try:
        with zipfile.ZipFile(export_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for i, v in enumerate(completed):
                # 生成安全的文件名
                safe_title = ''.join(
                    c for c in v.get('title', 'video') if c.isalnum() or c in '-_ '
                ).strip()[:50] or 'video'
                file_ext = '.mp4'
                filename = f'{i+1:02d}_{safe_title}{file_ext}'

                zf.write(v['result_path'], filename)

                if progress_callback:
                    progress_callback(int((i + 1) / len(completed) * 100))

        return {
            'status': 'success',
            'output_path': export_path,
            'file_count': len(completed),
        }
    except Exception as e:
        return {'status': 'error', 'message': f'ZIP 打包失败: {str(e)}'}
