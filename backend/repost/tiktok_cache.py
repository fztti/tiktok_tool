"""
TikTok 搜索结果缓存模块

架构：
  - Redis 优先：如果配置了 Redis 且连接成功，使用 Redis 做缓存
  - 内存降级：Redis 不可用时自动降级到进程内字典缓存
  - 零配置可用：没有 Redis 也能正常运行（只是用内存缓存）

缓存策略：
  - 按关键词缓存原始搜索结果（去重后的完整列表）
  - TTL 默认 300 秒（5 分钟），可在 .env 中调整
  - 缓存粒度：一个关键词一个缓存条目（不管请求多少条）
"""
import os
import json
import time
import logging
from typing import Optional, Dict, Any, List

logger = logging.getLogger(__name__)

# 内存缓存存储
_memory_store: Dict[str, tuple] = {}  # key -> (value_json: str, expiry: float)

# Redis 客户端（全局单例，连接一次复用）
_redis_client = None
_redis_available = False


def _get_redis_url() -> str:
    """从环境变量获取 Redis 连接 URL"""
    return os.environ.get('REDIS_URL', '').strip()


def _init_redis():
    """初始化 Redis 连接（只执行一次）"""
    global _redis_client, _redis_available

    if _redis_client is not None:
        return  # 已经初始化过了

    redis_url = _get_redis_url()
    if not redis_url:
        logger.info('[cache] 未配置 REDIS_URL，使用内存缓存')
        _redis_available = False
        _redis_client = None  # 标记为已初始化
        return

    try:
        import redis as redis_module
        _redis_client = redis_module.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=3,   # 连接超时 3 秒
            socket_timeout=3,           # 读写超时 3 秒
        )
        _redis_client.ping()  # 验证连接
        _redis_available = True
        logger.info(f'[cache] Redis 连接成功: {redis_url}')
    except Exception as e:
        logger.warning(f'[cache] Redis 连接失败 ({e})，降级到内存缓存')
        _redis_available = False
        _redis_client = None


def get_cache(key: str) -> Optional[str]:
    """
    从缓存中获取数据

    Args:
        key: 缓存键名

    Returns:
        Optional[str]: 缓存的 JSON 字符串，未命中返回 None
    """
    global _redis_available, _redis_client
    _init_redis()

    # 优先 Redis
    if _redis_available and _redis_client:
        try:
            data = _redis_client.get(key)
            if data:
                logger.debug(f'[cache] Redis 命中: {key}')
                return data
        except Exception as e:
            logger.warning(f'[cache] Redis 读取失败 ({e})，降级到内存')
            _redis_available = False

    # 降级到内存
    entry = _memory_store.get(key)
    if entry:
        value, expiry = entry
        if time.time() < expiry:
            logger.debug(f'[cache] 内存命中: {key}')
            return value
        else:
            # 过期了，清理
            del _memory_store[key]

    logger.debug(f'[cache] 未命中: {key}')
    return None


def set_cache(key: str, value: str, ttl: int = 300):
    """
    写入缓存

    Args:
        key: 缓存键名
        value: 要缓存的 JSON 字符串
        ttl: 过期时间（秒），默认 300
    """
    global _redis_available, _redis_client
    _init_redis()

    # 写入 Redis
    if _redis_available and _redis_client:
        try:
            _redis_client.setex(key, ttl, value)
            logger.debug(f'[cache] Redis 写入: {key} (TTL={ttl}s)')
        except Exception as e:
            logger.warning(f'[cache] Redis 写入失败 ({e})，降级到内存')
            _redis_available = False

    # 写入内存（始终写入，确保降级时也有缓存）
    _memory_store[key] = (value, time.time() + ttl)
    logger.debug(f'[cache] 内存写入: {key} (TTL={ttl}s)')


def delete_cache(key: str):
    """删除缓存"""
    _init_redis()

    if _redis_available and _redis_client:
        try:
            _redis_client.delete(key)
        except Exception:
            pass

    _memory_store.pop(key, None)


def clear_cache():
    """清空所有缓存（谨慎使用）"""
    _init_redis()

    if _redis_available and _redis_client:
        try:
            _redis_client.flushdb()
        except Exception:
            pass

    _memory_store.clear()


def search_cache_key(keyword: str) -> str:
    """
    生成搜索结果的缓存键名

    格式: tiktok_search:{keyword}
    注意：不包含 count，因为同一关键词的搜索结果可以复用，
    只需返回时截取需要的数量即可。
    """
    # 标准化关键词：去空格、小写
    normalized = keyword.strip().lower()
    return f'tiktok_search:{normalized}'


def get_cached_search(keyword: str) -> Optional[List[Dict[str, Any]]]:
    """
    获取缓存的搜索结果

    Args:
        keyword: 搜索关键词

    Returns:
        Optional[List[Dict]]: 缓存的视频列表，未命中返回 None
    """
    cache_key = search_cache_key(keyword)
    raw = get_cache(cache_key)
    if raw:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.warning(f'[cache] 缓存数据损坏: {cache_key}')
            delete_cache(cache_key)
    return None


def set_cached_search(keyword: str, videos: List[Dict[str, Any]], ttl: int = 300):
    """
    缓存搜索结果

    Args:
        keyword: 搜索关键词
        videos: 视频列表
        ttl: 过期时间（秒），默认 300
    """
    cache_key = search_cache_key(keyword)
    raw = json.dumps(videos, ensure_ascii=False, default=str)
    set_cache(cache_key, raw, ttl=ttl)