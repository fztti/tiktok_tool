"""
批量搬运模块 - FastAPI 路由层

P0 核心功能：搜索 → 批量下载 → 批量导出
所有路由前缀 /api/batch，与原换色路由 /api/* 和单条搬运 /api/repost 完全隔离。
"""
import os
import time
import uuid
import json
import threading
import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .batch_searcher import search_videos_async, search_videos, list_categories, search_by_keywords_multi, _get_related_keywords
from .batch_downloader import run_batch_download, create_zip_export


router = APIRouter(prefix='/api/batch', tags=['batch'])

# 批量任务状态内存缓存
BATCH_TASKS: dict = {}


class SearchRequest(BaseModel):
    """搜索请求"""
    query: str
    count: int = 20
    # 筛选门槛
    min_play_count: int = 0        # 最低播放量（0=不筛选）
    min_likes: int = 0             # 最低点赞数（0=不筛选）
    max_duration: int = 0          # 最大时长秒数（0=不限）
    min_duration: int = 0          # 最小时长秒数（0=不限）
    # 排序字段
    sort_by: str = 'play_count'    # 排序字段: weight / play_count / likes / duration / create_time
    # TikTok 搜索排序方式
    sort_type: str = 'top'         # TikTok 排序: 'top'=综合排序, 'latest'=最新发布
    # 发布时间筛选
    publish_time: int = 0          # 0=不限, 7=最近一周, 30=最近一月, 365=最近一年


class StartBatchRequest(BaseModel):
    """启动批量下载请求"""
    task_id: str
    # 选中要下载的视频 ID 列表（为空则下载全部）
    selected_ids: list = []
    # 去水印强度
    watermark_mode: str = 'auto'  # off / auto / force
    # 是否转码标准化
    do_normalize: bool = True
    # 目标尺寸
    target_width: int = 0
    target_height: int = 0


# ------------------------------------------------------------------
# 搜索接口
# ------------------------------------------------------------------

# =========================================================================
# 动态缓冲搜索量计算
#
# 原理：筛选条件越严格，需要的原始数据越多。
# 根据筛选条件的数量和门槛值，自动放大搜索量，
# 确保筛选后仍有足够的结果返回给用户。
# =========================================================================

MAX_SEARCH_COUNT = 100  # 搜索引擎最大支持数

def _calculate_search_count(requested: int, req: SearchRequest) -> int:
    """
    根据筛选条件动态计算需要搜索的原始数据量（v2 增强版）

    策略：
      1. 无筛选条件 → 搜索 1.5x 请求量，确保数据有富余
      2. 有筛选条件 → 根据门槛严格度激进放大搜索量
      3. 最小保证量：有筛选条件时至少 3x 请求量
      4. 最终上限 MAX_SEARCH_COUNT（100）

    Args:
        requested: 用户请求的视频数量
        req: 完整的搜索请求（含筛选条件）

    Returns:
        int: 实际需要搜索的原始数量
    """
    # 统计有多少个筛选条件被激活
    filter_count = 0
    if req.min_play_count > 0: filter_count += 1
    if req.min_likes > 0:       filter_count += 1
    if req.min_duration > 0:   filter_count += 1
    if req.max_duration > 0:   filter_count += 1

    # 无筛选 → 1.5x 缓冲，确保数据有富余
    if filter_count == 0:
        return min(int(requested * 1.5), MAX_SEARCH_COUNT)

    # ================================================================
    # 有筛选条件 → 计算严格度放大倍数
    # ================================================================
    strictness = 1.0

    # --- 播放量门槛 ---
    if req.min_play_count >= 10_000_000:
        strictness += 3.0   # 千万级播放：极严格
    elif req.min_play_count >= 5_000_000:
        strictness += 2.5   # 五百万级
    elif req.min_play_count >= 1_000_000:
        strictness += 2.0   # 百万级
    elif req.min_play_count >= 500_000:
        strictness += 1.5
    elif req.min_play_count >= 100_000:
        strictness += 1.0
    elif req.min_play_count >= 50_000:
        strictness += 0.5

    # --- 点赞数门槛 ---
    if req.min_likes >= 1_000_000:
        strictness += 3.0
    elif req.min_likes >= 500_000:
        strictness += 2.5
    elif req.min_likes >= 100_000:
        strictness += 2.0
    elif req.min_likes >= 50_000:
        strictness += 1.5
    elif req.min_likes >= 10_000:
        strictness += 1.0
    elif req.min_likes >= 5_000:
        strictness += 0.5

    # --- 时长筛选 ---
    if req.min_duration > 0: strictness += 0.5
    if req.max_duration > 0: strictness += 0.5

    # --- 多条件叠加惩罚 ---
    # 超过 1 个筛选条件时，每多一个额外 +1.0
    if filter_count > 1:
        strictness += (filter_count - 1) * 1.0

    # --- 最终计算 ---
    search_count = int(requested * strictness)
    search_count = max(requested * 3, search_count)   # 至少 3x 请求量
    search_count = min(search_count, MAX_SEARCH_COUNT)  # 不超过上限

    return search_count


@router.get('/categories')
async def get_categories():
    """获取服装类目预设列表"""
    return {'status': 'success', 'categories': list_categories()}


@router.post('/search')
async def search(req: SearchRequest):
    """搜索 TikTok 视频（使用 Playwright 浏览器自动化 + 多关键词聚合）"""
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail='请输入搜索关键词')

    # 限制最大搜索数量
    count = max(1, min(req.count, 50))

    # 动态计算缓冲搜索量：筛选条件越严格，需要的原始数据越多
    search_count = _calculate_search_count(count, req)
    print(f'[batch_router] 请求 {count} 条 | 筛选严格度={search_count/count:.1f}x | 实际搜索 {search_count} 条', flush=True)

    # ================================================================
    # 多关键词聚合搜索策略
    #
    # 当请求量 >= 15 时，自动检测关键词是否属于某个预设服装类目。
    # 如果是，搜索该类目下所有相关关键词并合并去重，
    # 大幅增加可用数据量，确保筛选后有足够结果。
    # ================================================================
    MULTI_KEYWORD_THRESHOLD = 15
    related_keywords = _get_related_keywords(req.query)

    if len(related_keywords) > 1 and count >= MULTI_KEYWORD_THRESHOLD:
        # 多关键词聚合搜索
        print(f'[batch_router] 启用多关键词聚合搜索: {related_keywords} | sort_type={req.sort_type} publish_time={req.publish_time}', flush=True)
        res = await search_by_keywords_multi(related_keywords, search_count, sort_type=req.sort_type, publish_time=req.publish_time)
    else:
        # 单关键词搜索
        print(f'[batch_router] 单关键词搜索: "{req.query}" | sort_type={req.sort_type} publish_time={req.publish_time}', flush=True)
        res = await search_videos_async(req.query, search_count, sort_type=req.sort_type, publish_time=req.publish_time)

    if res.get('status') != 'success':
        return {
            'status': 'error',
            'message': res.get('message', '搜索失败'),
            'videos': [],
            'query': req.query,
        }

    # 应用筛选条件
    videos = res.get('videos', [])
    print(f'[batch_router] 搜索引擎返回 {len(videos)} 条原始视频，开始筛选...', flush=True)
    if req.min_play_count > 0:
        before = len(videos)
        videos = [v for v in videos if v.get('play_count', 0) >= req.min_play_count]
        print(f'[batch_router]   播放量 >= {req.min_play_count}: {before} → {len(videos)}', flush=True)
    if req.min_likes > 0:
        before = len(videos)
        videos = [v for v in videos if v.get('likes', 0) >= req.min_likes]
        print(f'[batch_router]   点赞数 >= {req.min_likes}: {before} → {len(videos)}', flush=True)
    if req.min_duration > 0:
        before = len(videos)
        videos = [v for v in videos if v.get('duration', 0) >= req.min_duration]
        print(f'[batch_router]   时长 >= {req.min_duration}s: {before} → {len(videos)}', flush=True)
    if req.max_duration > 0:
        before = len(videos)
        videos = [v for v in videos if v.get('duration', 0) <= req.max_duration]
        print(f'[batch_router]   时长 <= {req.max_duration}s: {before} → {len(videos)}', flush=True)

    # ------------------------------------------------------------
    # 排序
    # ------------------------------------------------------------
    sort_field = req.sort_by or 'play_count'
    if sort_field == 'weight':
        # 综合权重（已经在 searcher 中计算过 weight_score）
        # 如果 weight_score 不存在，降级到播放量排序
        if videos and 'weight_score' in videos[0]:
            videos.sort(key=lambda v: v.get('weight_score', 0), reverse=True)
            print(f'[batch_router] 按综合权重排序: weight_score', flush=True)
        else:
            videos.sort(key=lambda v: v.get('play_count', 0), reverse=True)
            print(f'[batch_router] weight_score 不可用，降级到播放量排序', flush=True)
    elif sort_field == 'create_time':
        # 按发布时间排序（最新的在前）
        videos.sort(key=lambda v: v.get('create_time', 0), reverse=True)
        print(f'[batch_router] 按发布时间排序', flush=True)
    elif sort_field in ('play_count', 'likes', 'duration'):
        videos.sort(key=lambda v: v.get(sort_field, 0), reverse=True)
        print(f'[batch_router] 按 {sort_field} 排序', flush=True)
    else:
        # 默认按综合权重
        if videos and 'weight_score' in videos[0]:
            videos.sort(key=lambda v: v.get('weight_score', 0), reverse=True)
        else:
            videos.sort(key=lambda v: v.get('play_count', 0), reverse=True)

    # 截取到请求量
    final_videos = videos[:count]
    print(f'[batch_router] 最终结果: {len(final_videos)} 条（目标 {count} 条）', flush=True)

    # 创建批量任务记录
    task_id = f'batch_{str(uuid.uuid4())[:8]}'
    BATCH_TASKS[task_id] = {
        'task_id': task_id,
        'query': req.query,
        'status': 'results_ready',
        'videos': final_videos,
        'total': len(final_videos),
        'completed_count': 0,
        'error_count': 0,
        'progress': 0,
        'created_at': time.time(),
    }

    return {
        'status': 'success',
        'task_id': task_id,
        'query': req.query,
        'videos': final_videos,
        'from_cache': res.get('from_cache', False),
        'multi_keyword': len(related_keywords) > 1 and count >= MULTI_KEYWORD_THRESHOLD,
    }


# ------------------------------------------------------------------
# 批量下载接口
# ------------------------------------------------------------------

@router.post('/start')
async def start_batch(req: StartBatchRequest):
    """启动批量下载任务"""
    if req.task_id not in BATCH_TASKS:
        raise HTTPException(status_code=404, detail='无效任务 ID，请先搜索')

    task = BATCH_TASKS[req.task_id]
    if task['status'] == 'downloading':
        raise HTTPException(status_code=400, detail='该任务正在下载中，请稍候')

    # 筛选要下载的视频
    videos = task['videos']
    if req.selected_ids:
        # 只下载选中的
        selected_set = set(str(sid) for sid in req.selected_ids)
        for v in videos:
            v['_selected'] = str(v['id']) in selected_set
        to_download = [v for v in videos if v.get('_selected')]
        if not to_download:
            raise HTTPException(status_code=400, detail='未选中任何视频')
        # 标记未选中的为 skipped
        for v in videos:
            if not v.get('_selected'):
                v['status'] = 'skipped'
    else:
        # 下载全部
        to_download = videos

    # 更新任务配置
    task['watermark_mode'] = req.watermark_mode
    task['do_normalize'] = req.do_normalize
    task['target_width'] = req.target_width
    task['target_height'] = req.target_height
    task['total'] = len(to_download)

    # 启动后台线程
    thread = threading.Thread(
        target=run_batch_download,
        args=(task, _storage_dir()),
        daemon=True,
    )
    thread.start()

    return {'status': 'started', 'task_id': req.task_id, 'total': len(to_download)}


@router.get('/status/{task_id}')
async def get_status(task_id: str):
    """查询批量任务进度"""
    if task_id not in BATCH_TASKS:
        raise HTTPException(status_code=404, detail='不存在的批量任务')
    return BATCH_TASKS[task_id]


@router.get('/stream/{task_id}')
async def stream_progress(task_id: str):
    """
    SSE 流式推送批量任务进度

    每 800ms 推送一次任务状态，直到任务完成或出错。
    """
    if task_id not in BATCH_TASKS:
        raise HTTPException(status_code=404, detail='不存在的批量任务')

    async def event_generator():
        task = BATCH_TASKS[task_id]
        while True:
            # 序列化任务状态
            data = _serialize_task(task)
            yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

            # 判断是否结束
            if task['status'] in ('completed', 'partial', 'error'):
                break

            await asyncio.sleep(0.8)

    return StreamingResponse(
        event_generator(),
        media_type='text/event-stream',
    )


@router.post('/export/{task_id}')
async def export_zip(task_id: str):
    """导出 ZIP 包"""
    if task_id not in BATCH_TASKS:
        raise HTTPException(status_code=404, detail='不存在的批量任务')

    task = BATCH_TASKS[task_id]
    if task['status'] not in ('completed', 'partial'):
        raise HTTPException(status_code=400, detail='任务尚未完成，无法导出')

    export_dir = os.path.join(_storage_dir(), 'batch_exports')
    os.makedirs(export_dir, exist_ok=True)
    export_path = os.path.join(export_dir, f'batch_{task_id}.zip')

    res = create_zip_export(task, export_path)
    if res.get('status') != 'success':
        raise HTTPException(status_code=500, detail=res.get('message', '导出失败'))

    return {
        'status': 'success',
        'task_id': task_id,
        'export_url': f'/storage/batch_exports/batch_{task_id}.zip',
        'file_count': res['file_count'],
    }


@router.get('/export_csv/{task_id}')
async def export_csv(task_id: str):
    """导出 CSV 元数据清单"""
    if task_id not in BATCH_TASKS:
        raise HTTPException(status_code=404, detail='不存在的批量任务')

    task = BATCH_TASKS[task_id]
    videos = task.get('videos', [])

    # 构建 CSV 内容
    import csv
    import io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['序号', '标题', '作者', '时长(秒)', 'URL', '状态', '结果链接', '错误信息'])

    for i, v in enumerate(videos):
        writer.writerow([
            i + 1,
            v.get('title', ''),
            v.get('author', ''),
            v.get('duration', 0),
            v.get('url', ''),
            v.get('status', ''),
            v.get('result_url', ''),
            v.get('error', ''),
        ])

    csv_content = output.getvalue()
    output.close()

    from fastapi.responses import Response
    return Response(
        content=csv_content,
        media_type='text/csv; charset=utf-8',
        headers={
            'Content-Disposition': f'attachment; filename="batch_{task_id}.csv"'
        }
    )


# ------------------------------------------------------------------
# 工具函数
# ------------------------------------------------------------------

def _storage_dir() -> str:
    """获取/创建存储目录"""
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    storage = os.path.join(base, 'storage')
    os.makedirs(storage, exist_ok=True)
    return storage


def _serialize_task(task: dict) -> dict:
    """序列化任务状态用于 SSE 推送（去掉不可序列化的字段）"""
    # 创建浅拷贝避免修改原任务
    result = {
        'task_id': task.get('task_id'),
        'query': task.get('query'),
        'status': task.get('status'),
        'total': task.get('total', 0),
        'completed_count': task.get('completed_count', 0),
        'error_count': task.get('error_count', 0),
        'progress': task.get('progress', 0),
        'videos': [],
    }

    for v in task.get('videos', []):
        result['videos'].append({
            'id': v.get('id'),
            'title': v.get('title', ''),
            'author': v.get('author', ''),
            'duration': v.get('duration', 0),
            'thumbnail': v.get('thumbnail', ''),
            'url': v.get('url', ''),
            'status': v.get('status', 'pending'),
            'progress': v.get('progress', 0),
            'result_url': v.get('result_url'),
            'error': v.get('error'),
        })

    return result