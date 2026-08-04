"""
TikTok 批量搜索引擎 v2 - 基于 Playwright 浏览器自动化

搜索策略：
  - 使用 Playwright 驱动 Chromium 浏览器，模拟真实用户搜索行为
  - 浏览器自动处理 X-Bogus、msToken 等反爬签名
  - 不需要 ms_token，零配置即可使用

设计原则：
  - 输出数据格式统一，前端无需关心后端搜索策略
  - 与现有 batch_downloader.py 管线完全兼容
"""
import asyncio
from typing import Dict, Any, List

from .tiktok_searcher import (
    search_by_keyword as _tiktok_search_async,
    search_sync,
    list_categories,
    get_category_keywords,
    GARMENT_CATEGORIES,
    search_by_keywords_multi,
    _get_related_keywords,
)


async def search_videos_async(query: str, count: int = 20, sort_type: str = 'top', publish_time: int = 0) -> Dict[str, Any]:
    """
    异步搜索 TikTok 视频列表

    使用 Playwright 浏览器自动化按关键词搜索热门视频。

    Args:
        query: 搜索关键词（如 "dress outfit"、"连衣裙穿搭"）
        count: 期望返回的视频数量（1-50）
        sort_type: 排序方式，'top'=综合排序, 'latest'=最新发布
        publish_time: 发布时间筛选，0=不限, 7=最近一周, 30=最近一月, 365=最近一年

    Returns:
        dict: {
            status: 'success' | 'error',
            query: str,
            videos: List[Dict],
            message: str (失败时),
        }
    """
    return await _tiktok_search_async(query, count, sort_type=sort_type, publish_time=publish_time)


def search_videos(query: str, count: int = 20, sort_type: str = 'top', publish_time: int = 0) -> Dict[str, Any]:
    """
    同步搜索 TikTok 视频列表（兼容旧接口）

    内部使用 asyncio.run() 驱动异步 Playwright。
    """
    return search_sync(query, count, sort_type=sort_type, publish_time=publish_time)


# 向下兼容：保留原有函数签名
search_by_keyword = search_videos