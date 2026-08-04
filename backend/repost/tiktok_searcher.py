"""
TikTok 搜索引擎 v2 - 基于 Playwright 浏览器自动化

技术原理：
  - 使用 Playwright 驱动 Chromium 浏览器，模拟真实用户搜索行为
  - 打开 TikTok 搜索页面后，浏览器自动加载并执行 JavaScript
  - 自动生成 X-Bogus 签名、msToken 等反爬参数（浏览器原生行为）
  - 拦截搜索 API 响应，提取视频数据
  - 不需要 ms_token，不需要任何手动配置

与旧版（TikTokApi）的区别：
  - 零配置：用户无需从浏览器 Cookie 中提取任何 token
  - 更可靠：使用真实浏览器环境，行为更接近真实用户
  - 更可控：浏览器所有行为都可观察和调试

依赖：
  playwright >= 1.40.0
  （浏览器安装：python -m playwright install chromium）
"""
import os
import json
import time
import math
import asyncio
import logging
from typing import Dict, Any, List, Optional

from tiktok_config import PLAYWRIGHT_BROWSERS_PATH, PROXY_URL, CACHE_TTL
from .tiktok_cache import get_cached_search, set_cached_search

logger = logging.getLogger(__name__)

# =========================================================================
# 浏览器配置
# =========================================================================

# 模仿真实 Chrome 浏览器的 User-Agent
REAL_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/125.0.0.0 Safari/537.36'
)

# Chromium 启动参数（避免被检测为自动化工具）
CHROMIUM_ARGS = [
    '--no-sandbox',
    '--disable-blink-features=AutomationControlled',  # 隐藏 navigator.webdriver
    '--disable-features=IsolateOrigins,site-per-process',
    '--disable-web-security',
    '--disable-dev-shm-usage',
]

# 搜索 API 路径模式
SEARCH_API_PATTERN = '/api/search/item/full/'


def _build_search_url(keyword: str, sort_type: str = 'top', publish_time: int = 0) -> str:
    """
    构建 TikTok 搜索页面 URL，支持排序方式和发布时间筛选

    Args:
        keyword: 搜索关键词
        sort_type: 排序方式，'top'=综合排序, 'latest'=最新发布
        publish_time: 发布时间筛选，0=不限, 7=最近一周, 30=最近一月, 365=最近一年

    Returns:
        str: 完整的搜索页面 URL
    """
    import urllib.parse
    url = f'https://www.tiktok.com/search?q={urllib.parse.quote(keyword)}'
    if sort_type == 'latest':
        url += '&sort_type=1'
    if publish_time > 0:
        url += f'&publish_time={publish_time}'
    return url


# =========================================================================
# 反检测隐身脚本（完整模拟真实浏览器指纹）
# =========================================================================

ANTI_DETECT_SCRIPT = """
// =========================================================
// 反检测隐身脚本 v2 - 完整模拟真实浏览器指纹
// =========================================================

// 1. 覆盖 navigator.webdriver
Object.defineProperty(navigator, 'webdriver', {
    get: () => undefined,
    configurable: true,
});

// 2. 覆盖 chrome 对象
window.chrome = {
    runtime: {
        connect: () => {},
        sendMessage: () => {},
        onMessage: { addListener: () => {} },
        onConnect: { addListener: () => {} },
    },
    loadTimes: () => {},
    csi: () => {},
    app: { isInstalled: false, InstallState: { DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed' }, RunningState: { CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running' } },
};

// 3. 覆盖 permissions API
const originalQuery = navigator.permissions.query;
navigator.permissions.query = (params) => {
    if (params.name === 'notifications') {
        return Promise.resolve({ state: 'denied', onchange: null });
    }
    return originalQuery(params);
};

// 4. 覆盖 plugins 和 mimeTypes
Object.defineProperty(navigator, 'plugins', {
    get: () => [
        { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
        { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
        { name: 'Native Client', filename: 'internal-nacl-plugin' },
    ],
    configurable: true,
});

Object.defineProperty(navigator, 'mimeTypes', {
    get: () => [
        { type: 'application/pdf', suffixes: 'pdf', description: 'Portable Document Format' },
        { type: 'text/pdf', suffixes: 'pdf', description: 'Portable Document Format' },
    ],
    configurable: true,
});

// 5. 覆盖 languages
Object.defineProperty(navigator, 'languages', {
    get: () => ['en-US', 'en'],
    configurable: true,
});

// 6. 覆盖 platform
Object.defineProperty(navigator, 'platform', {
    get: () => 'Win32',
    configurable: true,
});

// 7. 覆盖 hardwareConcurrency
Object.defineProperty(navigator, 'hardwareConcurrency', {
    get: () => 8,
    configurable: true,
});

// 8. 覆盖 deviceMemory
Object.defineProperty(navigator, 'deviceMemory', {
    get: () => 8,
    configurable: true,
});

// 9. 覆盖 webgl 指纹
const getParameterProxy = WebGLRenderingContext.prototype.getParameter;
WebGLRenderingContext.prototype.getParameter = function(parameter) {
    if (parameter === 37445) return 'Intel Inc.';
    if (parameter === 37446) return 'Intel Iris OpenGL Engine';
    return getParameterProxy.call(this, parameter);
};

// 10. 覆盖 connection 对象
Object.defineProperty(navigator, 'connection', {
    get: () => ({
        effectiveType: '4g',
        rtt: 50,
        downlink: 10,
        saveData: false,
    }),
    configurable: true,
});

// 11. 覆盖电池 API
if (navigator.getBattery) {
    const originalGetBattery = navigator.getBattery.bind(navigator);
    navigator.getBattery = () => originalGetBattery().then(battery => {
        Object.defineProperties(battery, {
            charging: { get: () => true },
            chargingTime: { get: () => 0 },
            dischargingTime: { get: () => Infinity },
            level: { get: () => 0.92 },
        });
        return battery;
    });
}

// 12. 覆盖 Screen 属性
Object.defineProperties(window.screen, {
    availWidth: { get: () => 1280 },
    availHeight: { get: () => 720 },
    width: { get: () => 1280 },
    height: { get: () => 720 },
    colorDepth: { get: () => 24 },
    pixelDepth: { get: () => 24 },
    availLeft: { get: () => 0 },
    availTop: { get: () => 0 },
});
"""


# =========================================================================
# 浏览器复用管理
#
# 原理：第一次搜索时启动 Playwright Chromium 浏览器，
#       后续搜索复用同一个浏览器实例，避免每次重新启动。
#       浏览器空闲 5 分钟无搜索请求后自动关闭。
# =========================================================================

# 全局浏览器实例
_playwright_instance = None
_browser_instance = None
_context_instance = None
_browser_lock = asyncio.Lock()
_last_browser_use_time = 0
BROWSER_IDLE_TIMEOUT = 300  # 浏览器空闲超时（秒），5 分钟无搜索自动关闭


async def _ensure_browser():
    """
    获取可复用的浏览器实例

    如果浏览器实例已存在且连接正常，直接返回；
    否则重新创建浏览器和上下文。

    Returns:
        tuple: (browser, context) — Playwright 浏览器和上下文实例
    """
    global _playwright_instance, _browser_instance, _context_instance, _last_browser_use_time

    async with _browser_lock:
        # 如果浏览器还在，直接复用
        if _browser_instance and _browser_instance.is_connected():
            _last_browser_use_time = time.time()
            return _browser_instance, _context_instance

        # 关闭旧的 Playwright 实例（如果有）
        try:
            if _browser_instance:
                await _browser_instance.close()
            if _playwright_instance:
                await _playwright_instance.stop()
        except Exception:
            pass

        from playwright.async_api import async_playwright

        # 构建启动选项
        launch_kwargs = {
            'headless': True,
            'args': CHROMIUM_ARGS + [
                '--hide-scrollbars',
                '--mute-audio',
            ],
        }

        # 如果配置了自定义 Playwright 浏览器路径，设置环境变量
        if PLAYWRIGHT_BROWSERS_PATH and os.path.isdir(PLAYWRIGHT_BROWSERS_PATH):
            os.environ['PLAYWRIGHT_BROWSERS_PATH'] = PLAYWRIGHT_BROWSERS_PATH

        logger.info('[browser] 启动 Playwright Chromium 浏览器（headless=True）')
        _playwright_instance = await async_playwright().start()
        _browser_instance = await _playwright_instance.chromium.launch(**launch_kwargs)

        # 创建浏览器上下文 - 完整模拟真实用户环境
        context_kwargs = {
            'user_agent': REAL_USER_AGENT,
            'viewport': {'width': 1280, 'height': 720},
            'locale': 'en-US',
            'timezone_id': 'America/New_York',
            'device_scale_factor': 1.0,
            'has_touch': False,
            'is_mobile': False,
            'color_scheme': 'light',
            'reduced_motion': 'no-preference',
            'forced_colors': 'none',
            'accept_downloads': False,
            'extra_http_headers': {
                'Accept-Language': 'en-US,en;q=0.9',
                'Sec-Ch-Ua': '"Not/A)Brand";v="99", "Google Chrome";v="125", "Chromium";v="125"',
                'Sec-Ch-Ua-Mobile': '?0',
                'Sec-Ch-Ua-Platform': '"Windows"',
            },
        }
        if PROXY_URL:
            context_kwargs['proxy'] = {'server': PROXY_URL}
            logger.info(f'[browser] 使用代理: {PROXY_URL}')

        _context_instance = await _browser_instance.new_context(**context_kwargs)

        # 注入反检测隐身脚本
        await _context_instance.add_init_script(ANTI_DETECT_SCRIPT)

        _last_browser_use_time = time.time()
        logger.info('[browser] 浏览器启动完成，已注入反检测脚本')
        return _browser_instance, _context_instance


async def close_browser():
    """主动关闭浏览器实例（服务关闭时调用）"""
    global _playwright_instance, _browser_instance, _context_instance

    async with _browser_lock:
        try:
            if _browser_instance:
                await _browser_instance.close()
                logger.info('[browser] 浏览器已关闭')
        except Exception:
            pass
        try:
            if _playwright_instance:
                await _playwright_instance.stop()
                logger.info('[browser] Playwright 已停止')
        except Exception:
            pass
        _browser_instance = None
        _context_instance = None
        _playwright_instance = None

# =========================================================================
# 服装类目预设关键词（丰富 8 类，含中英文）
# =========================================================================
GARMENT_CATEGORIES = {
    'dress': {
        'label': '👗 连衣裙',
        'keywords': [
            'dress outfit', 'summer dress', 'long dress', '连衣裙穿搭',
            'bodycon dress', 'maxi dress', 'cocktail dress',
        ],
    },
    'tshirt': {
        'label': '👕 T恤',
        'keywords': [
            'tshirt outfit', 't-shirt styling', 'casual tee', 'T恤穿搭',
            'white tshirt outfit', 'graphic tee',
        ],
    },
    'jacket': {
        'label': '🧥 外套',
        'keywords': [
            'jacket outfit', 'coat styling', 'winter jacket', '外套穿搭',
            'leather jacket', 'blazer outfit', 'denim jacket',
        ],
    },
    'pants': {
        'label': '👖 裤子',
        'keywords': [
            'pants outfit', 'trouser styling', 'wide leg pants', '裤子穿搭',
            'cargo pants', 'jeans outfit', 'slacks',
        ],
    },
    'skirt': {
        'label': '🩱 裙子（半身）',
        'keywords': [
            'skirt outfit', 'mini skirt', 'midi skirt', '半身裙穿搭',
            'pleated skirt', 'leather skirt', 'pencil skirt',
        ],
    },
    'hoodie': {
        'label': '🧶 卫衣',
        'keywords': [
            'hoodie outfit', 'streetwear hoodie', 'oversized hoodie', '卫衣穿搭',
            'cropped hoodie', 'zip hoodie',
        ],
    },
    'shirt': {
        'label': '👔 衬衫',
        'keywords': [
            'shirt outfit', 'button up shirt', 'white shirt', '衬衫穿搭',
            'silk shirt', 'linen shirt', 'oversized shirt',
        ],
    },
    'shorts': {
        'label': '🩲 短裤',
        'keywords': [
            'shorts outfit', 'denim shorts', 'summer shorts', '短裤穿搭',
            'bike shorts', 'bermuda shorts', 'high waist shorts',
        ],
    },
}


# =========================================================================
# 核心搜索函数
# =========================================================================

async def search_by_keyword(keyword: str, count: int = 20, sort_type: str = 'top', publish_time: int = 0) -> Dict[str, Any]:
    """
    按关键词搜索 TikTok 热门视频（Playwright 浏览器自动化 + 缓存）

    搜索流程：
      1. 检查缓存：如果同一个关键词最近搜索过，直接返回缓存结果
         （注意：使用非默认排序或时间筛选时跳过缓存，确保结果新鲜）
      2. 缓存未命中：启动 Playwright 浏览器自动化搜索
      3. 写入缓存：将搜索结果缓存起来，下次直接命中

    Args:
        keyword: 搜索关键词（如 "dress outfit"、"连衣裙穿搭"）
        count: 期望返回的视频数量（1-100）
        sort_type: 排序方式，'top'=综合排序, 'latest'=最新发布
        publish_time: 发布时间筛选，0=不限, 7=最近一周, 30=最近一月, 365=最近一年

    Returns:
        dict: {
            status: 'success' | 'error',
            query: str,
            videos: List[Dict],
            message: str (失败时),
            from_cache: bool (是否来自缓存),
        }
    """
    if not keyword or not keyword.strip():
        return {'status': 'error', 'message': '搜索关键词不能为空', 'videos': []}

    keyword = keyword.strip()
    count = max(1, min(count, 100))

    # ============================================================
    # 步骤 1: 检查缓存（仅默认排序使用缓存，时间筛选跳过缓存）
    # ============================================================
    use_cache = (sort_type == 'top' and publish_time == 0)
    if use_cache:
        cached_videos = get_cached_search(keyword)
        if cached_videos is not None:
            logger.info(f'[searcher] 缓存命中: keyword="{keyword}" | 缓存 {len(cached_videos)} 条')
            return {
                'status': 'success',
                'query': keyword,
                'videos': cached_videos,
                'from_cache': True,
            }

    # ============================================================
    # 步骤 2: 缓存未命中，启动 Playwright 搜索
    # ============================================================
    logger.info(f'[searcher] 缓存未命中: keyword="{keyword}" | sort_type={sort_type} publish_time={publish_time} | 启动 Playwright 搜索...')
    try:
        result = await _search_via_playwright(keyword, count, sort_type=sort_type, publish_time=publish_time)

        # 步骤 3: 搜索成功 → 写入缓存
        if result.get('status') == 'success':
            videos = result.get('videos', [])
            if videos and use_cache:
                set_cached_search(keyword, videos, ttl=CACHE_TTL)
                logger.info(f'[searcher] 搜索结果已缓存: {len(videos)} 条 (TTL={CACHE_TTL}s)')

        return result
    except Exception as e:
        logger.exception(f'Playwright 搜索异常: {e}')
        return {
            'status': 'error',
            'message': f'TikTok 搜索异常: {str(e)}',
            'videos': [],
        }


async def _search_via_playwright(keyword: str, count: int, sort_type: str = 'top', publish_time: int = 0) -> Dict[str, Any]:
    """
    使用 Playwright 浏览器自动化搜索 TikTok（复用全局浏览器实例）

    搜索策略：
      1. 复用全局浏览器实例，避免重复启动（详见 _ensure_browser）
      2. 从共享上下文中创建新页面
      3. 先访问 TikTok 首页获取 Cookie 和 Token
      4. 然后再导航到搜索页面，浏览器自动生成 X-Bogus 签名
      5. 拦截搜索 API 响应并提取数据
      6. 多策略兜底：DOM 提取 → 浏览器内 fetch → JavaScript 全局状态
    """
    # 获取或创建全局浏览器实例
    browser, context = await _ensure_browser()

    # 从共享上下文中创建新页面
    page = await context.new_page()

    try:
        # ============================================================
        # 步骤 1: 先访问 TikTok 首页，获取 Cookie 和 Token
        # ============================================================
        logger.info('步骤1: 先访问 TikTok 首页获取 Cookie...')
        try:
            await page.goto(
                'https://www.tiktok.com/',
                wait_until='networkidle',  # 等待网络空闲（SPA 完全加载）
                timeout=30000
            )
            logger.info('首页加载完成')

            # 模拟人类浏览行为
            await page.evaluate("window.scrollBy(0, 300)")
            await page.wait_for_timeout(1000)
            await page.evaluate("window.scrollBy(0, -100)")
            await page.wait_for_timeout(1000)

        except Exception as e:
            logger.warning(f'访问首页异常: {e}')
            await page.wait_for_timeout(3000)

        # ============================================================
        # 步骤 2: 导航到搜索页面，等待 API 响应
        # ============================================================
        # 构建搜索 URL（支持排序方式和发布时间筛选）
        search_url = _build_search_url(keyword, sort_type=sort_type, publish_time=publish_time)
        logger.info(f'步骤2: 导航到搜索页面: {search_url}')

        # 设置响应拦截器 - 在导航前注册
        api_responses = []

        async def on_response(response):
            if '/api/search' in response.url:
                try:
                    status = response.status
                    body = await response.text()
                    data = json.loads(body) if body else {}
                    if data:
                        api_responses.append({'url': response.url, 'data': data, 'status': status})
                except Exception:
                    pass

        page.on('response', on_response)

        # 使用 wait_for_response 和 networkidle 双重保障
        try:
            # 使用 networkidle 等待 SPA 完全加载并完成所有 API 调用
            await page.goto(search_url, wait_until='networkidle', timeout=45000)
            print(f'[searcher] 搜索页面完全加载: {page.url}', flush=True)

            # 等待数据加载 - 给 SPA 足够的时间发起 API 请求
            await page.wait_for_timeout(3000)

            # 检查页面内容
            try:
                body_text = await page.evaluate("() => document.body?.innerText?.slice(0, 500) || 'no body'")
                print(f'[searcher] 页面内容片段: {body_text[:200]}', flush=True)
            except Exception as e:
                print(f'[searcher] 读取页面内容失败: {e}', flush=True)

        except Exception as e:
            print(f'[searcher] 搜索页面导航异常: {e}', flush=True)
            await page.wait_for_timeout(5000)

        # ============================================================
        # 步骤 3: 提取数据 - 滚动触发无限滚动加载
        #
        # TikTok 搜索页面使用无限滚动加载更多结果。
        # 每次滚动都会触发浏览器 JavaScript 发起新的 API 请求，
        # 这些请求会自动携带正确的 X-Bogus 签名（由浏览器内 JS 计算生成）。
        #
        # 我们通过滚动页面来触发加载，同时拦截 API 响应收集数据。
        # 不用 page.request 手动调用 API，因为服务端请求没有 X-Bogus 签名。
        # ============================================================
        print(f'[searcher] 步骤3: 滚动页面触发无限滚动加载...', flush=True)

        # 等待初始数据加载完成（SPA 需要时间渲染和发起 API 调用）
        await page.wait_for_timeout(3000)

        # 统计初始 API 响应中的视频数量
        seen_ids = set()
        prev_count = 0
        for resp_data in api_responses:
            items = _extract_items_from_response(resp_data)
            for item in items:
                vid = str(item.get('id') or item.get('video_id') or '')
                if vid and vid not in seen_ids:
                    seen_ids.add(vid)
                    prev_count += 1

        print(f'[searcher] 初始数据: {prev_count} 个视频 (来自 {len(api_responses)} 个 API 响应)', flush=True)

        # 处理可能的登录弹窗（遮挡滚动）
        try:
            await page.evaluate("""
                () => {
                    // 尝试关闭登录弹窗
                    const closeBtns = document.querySelectorAll('[data-e2e="close"], button[class*="close"], [aria-label="Close"]');
                    for (const btn of closeBtns) {
                        btn.click();
                    }
                    // 点击空白区域取消弹窗
                    const modals = document.querySelectorAll('[class*="modal"], [class*="Modal"], [class*="dialog"], [class*="Dialog"]');
                    for (const m of modals) {
                        m.style.display = 'none';
                    }
                }
            """)
        except Exception:
            pass

        # 滚动加载更多数据
        max_scrolls = 30
        no_new_data_count = 0
        scroll_attempts = 0
        target_count = min(count, 100)

        for scroll_idx in range(max_scrolls):
            if prev_count >= target_count:
                print(f'[searcher] 已获取 {prev_count} 个视频，达到目标 {target_count} 个，停止滚动', flush=True)
                break

            # 滚动到可滚动容器底部触发无限滚动
            # TikTok 的搜索结果在 <MAIN> 容器内，不是 document 本身
            await page.evaluate("""
                () => {
                    // 找到可滚动的搜索结果容器
                    const containers = document.querySelectorAll('main, [class*="SearchGrid"], [class*="search"], [class*="feed"], [class*="list"]');
                    for (const el of containers) {
                        if (el.scrollHeight > el.clientHeight) {
                            el.scrollTop = el.scrollHeight;
                            break;
                        }
                    }
                }
            """)
            await page.wait_for_timeout(2500)

            # 重新统计去重后的视频数量
            seen_ids.clear()
            current_count = 0
            for resp_data in api_responses:
                items = _extract_items_from_response(resp_data)
                for item in items:
                    vid = str(item.get('id') or item.get('video_id') or '')
                    if vid and vid not in seen_ids:
                        seen_ids.add(vid)
                        current_count += 1

            new_items = current_count - prev_count
            print(f'[searcher] 滚动 {scroll_idx+1}: 累计 {current_count} 个视频 (+{new_items})', flush=True)

            if new_items == 0:
                no_new_data_count += 1
                if no_new_data_count >= 6:
                    print(f'[searcher] 连续 {no_new_data_count} 次滚动无新数据，停止滚动', flush=True)
                    break
            else:
                no_new_data_count = 0

            prev_count = current_count
            scroll_attempts += 1

        print(f'[searcher] 滚动结束: 共滚动 {scroll_attempts} 次, 去重后 {prev_count} 个视频', flush=True)

        if prev_count == 0:
            # 全量降级到 DOM 提取
            print(f'[searcher] 滚动未获取到数据，尝试 DOM 提取...', flush=True)
            await page.wait_for_timeout(2000)
            await _extract_from_dom(page, api_responses, keyword)

        # ============================================================
        # 解析搜索结果
        # ============================================================
        videos = _parse_search_results(api_responses, keyword, count)

        if not videos:
            logger.warning('搜索未返回任何视频')
            return {
                'status': 'error',
                'message': '搜索未返回结果（可能被 TikTok 限流或需要代理）',
                'videos': [],
                'query': keyword,
            }

        # ============================================================
        # 排序：按综合权重评分降序（模仿 TikTok 综合排序）
        # ============================================================
        videos = _sort_videos_by_weight(videos, keyword)

        logger.info(f'搜索成功，获取到 {len(videos)} 个视频（已按综合权重排序）')
        return {
            'status': 'success',
            'videos': videos[:count],
            'query': keyword,
        }

    finally:
        # 只关闭页面，不关闭浏览器（由 _ensure_browser 管理浏览器生命周期）
        await page.close()
        logger.info('搜索页面已关闭（浏览器实例保持打开）')


async def _extract_from_dom(
    page: 'Page', api_responses: List[dict], keyword: str
) -> None:
    """
    从页面 DOM 中提取搜索数据（API 拦截失败时的兜底策略）

    尝试从以下来源提取：
      1. window.__INITIAL_STATE__（TikTok 旧版页面）
      2. window.SIGI_STATE（TikTok 新版页面）
      3. #__NEXT_DATA__ script 标签（Next.js 页面）
      4. #__UNIVERSAL_DATA_FOR_REHYDRATION__ script 标签（TikTok 最新 SPA 页面）
    """
    try:
        # 尝试从多个可能的全局变量/script 标签中提取数据
        dom_data = await page.evaluate("""() => {
            // 尝试 1: __INITIAL_STATE__
            if (window.__INITIAL_STATE__) {
                return JSON.stringify(window.__INITIAL_STATE__);
            }
            // 尝试 2: SIGI_STATE
            if (window.SIGI_STATE) {
                return JSON.stringify(window.SIGI_STATE);
            }
            // 尝试 3: __NEXT_DATA__ script
            const nextData = document.getElementById('__NEXT_DATA__');
            if (nextData) {
                return nextData.textContent;
            }
            // 尝试 4: __UNIVERSAL_DATA_FOR_REHYDRATION__ script (TikTok 最新 SPA)
            const universalData = document.getElementById('__UNIVERSAL_DATA_FOR_REHYDRATION__');
            if (universalData) {
                return universalData.textContent;
            }
            // 尝试 5: 查找所有 script[type="application/json"] 中较大的
            const scripts = document.querySelectorAll('script[type="application/json"]');
            let largest = null;
            for (const s of scripts) {
                if (s.textContent && s.textContent.length > 10000) {
                    if (!largest || s.textContent.length > largest.textContent.length) {
                        largest = s;
                    }
                }
            }
            if (largest) return largest.textContent;
            return null;
        }""")

        if dom_data:
            parsed = json.loads(dom_data)
            # 构造一个模拟的 API 响应格式
            fake_response = {
                'data': parsed,
                'from_dom': True,
            }
            api_responses.append(fake_response)
            logger.info('成功从页面 DOM 提取数据')

    except Exception as e:
        logger.debug(f'从 DOM 提取数据失败: {e}')


# =========================================================================
# 搜索结果解析
# =========================================================================

def _parse_search_results(
    api_responses: List[dict], keyword: str, count: int
) -> List[Dict[str, Any]]:
    """
    解析搜索 API 响应，提取视频信息

    支持多种响应格式：
      1. TikTok 搜索 API 标准格式（/api/search/item/full/）
      2. 从 DOM 提取的内嵌数据格式
    """
    videos = []
    seen_ids = set()

    for response in api_responses:
        items = _extract_items(response)
        if not items:
            continue

        for item in items:
            try:
                video = _normalize_item(item, keyword)
                if video and video['id'] not in seen_ids:
                    seen_ids.add(video['id'])
                    videos.append(video)
            except Exception as e:
                logger.debug(f'跳过异常视频项: {e}')
                continue

    return videos


def _count_items_in_response(response: dict) -> int:
    """
    快速统计一个 API 响应中的视频数量（用于滚动分页进度判断）

    不进行完整解析，只做粗略统计，避免性能开销。
    """
    data = response.get('data')
    if not data:
        return 0

    # 如果 data 已经是列表（from_api 格式）
    if isinstance(data, list):
        if len(data) > 0:
            # TikTok 搜索 API 格式: [{type: 1, item: {...}}, ...]
            if isinstance(data[0], dict) and 'item' in data[0]:
                return sum(1 for entry in data if entry.get('item'))
            return len(data)

    data = data or {}
    if isinstance(data, dict):
        # ================================================================
        # TikTok 搜索 API 标准格式: {"status_code": 0, "data": [...]}
        # ================================================================
        inner_data = data.get('data')
        if isinstance(inner_data, list):
            return len(inner_data)

        # 标准 API 响应
        for path in ['item_list', 'items', 'videos', 'itemList']:
            items = data.get(path)
            if isinstance(items, list):
                return len(items)

        # __UNIVERSAL_DATA_FOR_REHYDRATION__ 格式
        if 'SearchPage' in data or 'defaultScope' in data:
            search_data = data.get('SearchPage') or data.get('defaultScope', {}).get('SearchPage') or {}
            if isinstance(search_data, dict):
                sections = search_data.get('sections') or []
                total = 0
                for section in sections:
                    section_items = section.get('items') or []
                    total += len(section_items)
                return total

        # SIGI_STATE 格式
        searcher = data.get('Searcher') or {}
        searched_items = searcher.get('searched_items') or searcher.get('items') or []
        if isinstance(searched_items, list):
            return len(searched_items)

        item_module = data.get('ItemModule') or {}
        if isinstance(item_module, dict):
            return len(item_module)

    return 0


def _extract_items_from_response(response: dict) -> List[dict]:
    """
    从单个 API 响应中提取原始 item 列表（用于多页合并）

    与 _extract_items 的区别：
      - 不进行去重（由调用方负责）
      - 直接返回原始 item 列表
    """
    data = response.get('data')
    if not data:
        return []

    # 如果 data 已经是列表
    if isinstance(data, list):
        if len(data) > 0:
            if isinstance(data[0], dict) and 'item' in data[0]:
                items = []
                for entry in data:
                    item = entry.get('item') or {}
                    if item and isinstance(item, dict):
                        items.append(item)
                return items
        return data

    data = data or {}

    if isinstance(data, dict):
        # ================================================================
        # TikTok 搜索 API 标准格式:
        #   {"status_code": 0, "data": [{type:1, item:{...}}, ...]}
        # 先尝试从 data.data 提取，再尝试其他路径
        # ================================================================
        inner_data = data.get('data')
        if isinstance(inner_data, list) and len(inner_data) > 0:
            if isinstance(inner_data[0], dict) and 'item' in inner_data[0]:
                items = []
                for entry in inner_data:
                    item = entry.get('item') or {}
                    if item and isinstance(item, dict):
                        items.append(item)
                if items:
                    return items
            return inner_data

        # 标准搜索 API 响应（平铺格式）
        for path in ['item_list', 'items', 'videos', 'itemList']:
            items = data.get(path)
            if isinstance(items, list) and len(items) > 0:
                return items

        # __UNIVERSAL_DATA_FOR_REHYDRATION__ 格式
        search_data = data.get('SearchPage') or data.get('defaultScope', {}).get('SearchPage') or {}
        if isinstance(search_data, dict):
            sections = search_data.get('sections') or []
            all_items = []
            for section in sections:
                section_items = section.get('items') or []
                for si in section_items:
                    if isinstance(si, dict) and si.get('item'):
                        all_items.append(si['item'])
                    elif isinstance(si, dict):
                        all_items.append(si)
            if all_items:
                return all_items

        # SIGI_STATE 格式
        searcher = data.get('Searcher') or {}
        searched_items = searcher.get('searched_items') or searcher.get('items') or []
        if isinstance(searched_items, list) and len(searched_items) > 0:
            return searched_items

        item_module = data.get('ItemModule') or {}
        if isinstance(item_module, dict):
            return list(item_module.values())

    return []


def _extract_items(response: dict) -> List[dict]:
    """
    从 API 响应中提取视频 item 列表

    支持多种数据结构的路径：
      - 新格式 (from_api=True): response.data 已经是列表
      - 标准 API: response.data (item_list 或 items)
      - 内嵌数据: response.data.module_list[0].item_list
      - DOM 数据: response.data 下的各种结构
      - 通用 Rehydration 数据: __UNIVERSAL_DATA_FOR_REHYDRATION__
    """
    data = response.get('data')

    # 如果 data 已经是列表
    if isinstance(data, list):
        if len(data) > 0:
            # TikTok 搜索 API 格式: [{type: 1, item: {...}}, ...]
            if isinstance(data[0], dict) and 'item' in data[0]:
                items = []
                for entry in data:
                    item = entry.get('item') or {}
                    if item and isinstance(item, dict):
                        items.append(item)
                if items:
                    return items
        return data

    data = data or {}

    # 标准 TikTok 搜索 API 响应结构
    if isinstance(data, dict):
        # ================================================================
        # TikTok 搜索 API 标准格式:
        #   {"status_code": 0, "data": [{type:1, item:{...}}, ...]}
        # 先尝试从 data.data 提取，再尝试其他路径
        # ================================================================
        inner_data = data.get('data')
        if isinstance(inner_data, list) and len(inner_data) > 0:
            if isinstance(inner_data[0], dict) and 'item' in inner_data[0]:
                items = []
                for entry in inner_data:
                    item = entry.get('item') or {}
                    if item and isinstance(item, dict):
                        items.append(item)
                if items:
                    return items
            # 如果 items 有 id 字段，直接返回
            if isinstance(inner_data[0], dict) and ('id' in inner_data[0] or 'video_id' in inner_data[0]):
                return inner_data
            return inner_data

        # 尝试常见的 item 列表路径
        for path in ['item_list', 'items', 'videos', 'itemList']:
            items = data.get(path)
            if isinstance(items, list) and len(items) > 0:
                if isinstance(items[0], dict) and ('id' in items[0] or 'video_id' in items[0]):
                    return items

        # 查找 __UNIVERSAL_DATA_FOR_REHYDRATION__ 中的搜索数据
        if 'defaultScope' in data or 'SearchPage' in data:
            search_data = data.get('SearchPage') or data.get('defaultScope', {}).get('SearchPage') or {}
            if isinstance(search_data, dict):
                sections = search_data.get('sections') or []
                for section in sections:
                    items = section.get('items') or []
                    if items and isinstance(items[0], dict) and items[0].get('item'):
                        return [i['item'] for i in items if i.get('item')]
                    if items and isinstance(items[0], dict) and ('id' in items[0]):
                        return items

        # 如果是从 DOM 提取的 SIGI_STATE 结构
        searcher = data.get('Searcher') or {}
        searched_items = searcher.get('searched_items') or searcher.get('items') or []
        if isinstance(searched_items, list) and len(searched_items) > 0:
            return searched_items

        item_module = data.get('ItemModule') or {}
        if isinstance(item_module, dict):
            return list(item_module.values())

    return []


def _normalize_item(item: dict, keyword: str) -> Optional[Dict[str, Any]]:
    """
    将单个视频 item 标准化为统一格式

    兼容 TikTok 搜索 API 和 DOM 提取的两种数据格式。
    输出格式与旧版 tikwm/tiktokapi 解析结果一致。
    """
    # 提取视频 ID（支持多种字段名）
    video_id = str(
        item.get('id')
        or item.get('video_id')
        or item.get('ID', '')
    )
    if not video_id:
        return None

    # 标题/描述
    desc = (
        item.get('desc')
        or item.get('description')
        or item.get('desc', '')
        or ''
    )
    title = desc[:200] if desc else f'tiktok_{video_id}'

    # 作者信息（支持多种结构）
    author = ''
    author_data = item.get('author') or item.get('authorInfo') or {}
    if isinstance(author_data, dict):
        author = (
            author_data.get('uniqueId')
            or author_data.get('unique_id')
            or author_data.get('nickname')
            or author_data.get('nickName')
            or ''
        )
    elif isinstance(author_data, str):
        author = author_data

    # 视频数据（封面、时长等）
    video_data = item.get('video') or item.get('videoInfo') or {}
    if isinstance(video_data, dict):
        duration = 0
        try:
            duration = int(video_data.get('duration', 0) or 0)
        except (TypeError, ValueError):
            pass

        # 封面图
        thumbnail = ''
        cover_data = video_data.get('cover') or video_data.get('coverData') or {}
        if isinstance(cover_data, dict):
            url_list = cover_data.get('url_list') or cover_data.get('urlList') or []
            thumbnail = url_list[0] if url_list else ''
        elif isinstance(cover_data, str):
            thumbnail = cover_data
    else:
        duration = 0
        thumbnail = item.get('cover', '')

    # 统计数据
    stats = item.get('stats') or item.get('statsInfo') or {}
    if isinstance(stats, dict):
        try:
            play_count = int(
                stats.get('playCount')
                or stats.get('play_count')
                or stats.get('playCount', 0)
                or 0
            )
            likes = int(
                stats.get('diggCount')
                or stats.get('digg_count')
                or stats.get('likeCount')
                or stats.get('like_count')
                or 0
            )
            # 评论数（用于互动率计算）
            comments = int(
                stats.get('commentCount')
                or stats.get('comment_count')
                or 0
            )
            # 分享数
            shares = int(
                stats.get('shareCount')
                or stats.get('share_count')
                or 0
            )
        except (TypeError, ValueError):
            play_count = 0
            likes = 0
            comments = 0
            shares = 0
    else:
        play_count = 0
        likes = 0
        comments = 0
        shares = 0

    # ================================================================
    # 发布时间提取
    #
    # TikTok API 返回的 create_time 是 Unix 时间戳（秒）。
    # 如果是 DOM 格式，可能在 item 顶层或嵌套在 video 对象中。
    # ================================================================
    create_time = 0
    raw_ct = item.get('create_time') or item.get('createTime') or 0
    if raw_ct:
        try:
            create_time = int(raw_ct)
        except (TypeError, ValueError):
            pass
    if not create_time and isinstance(video_data, dict):
        raw_ct = video_data.get('create_time') or video_data.get('createTime') or 0
        if raw_ct:
            try:
                create_time = int(raw_ct)
            except (TypeError, ValueError):
                pass

    # 构建 TikTok 视频链接（用于后续 parser.py 下载）
    if author:
        url = f'https://www.tiktok.com/@{author}/video/{video_id}'
    else:
        url = f'https://www.tiktok.com/video/{video_id}'

    return {
        'id': video_id,
        'title': title,
        'author': author,
        'duration': duration,
        'thumbnail': thumbnail,
        'play_count': play_count,
        'likes': likes,
        'comments': comments,
        'shares': shares,
        'create_time': create_time,
        'url': url,
        'source': 'tiktok_search_playwright',
    }


# =========================================================================
# 综合权重评分（模仿 TikTok 综合排序算法）
#
# TikTok 的"综合排序"不是单纯按播放量排，而是综合考虑：
#   1. 互动率（点赞+评论+分享）/ 播放量 — 反映内容质量
#   2. 播放量绝对值 — 反映热度规模
#   3. 时效性 — 越新的视频权重越高
#   4. 内容相关性 — 标题与搜索关键词的匹配程度
# =========================================================================

def _calculate_weight_score(video: dict, keyword: str = '') -> float:
    """
    计算视频的综合权重评分（0-100 分）

    评分维度与权重分配：
      1. 播放量得分 (35%) — 对数归一化，避免头部效应
      2. 互动率得分 (30%) — 点赞+评论+分享 / 播放量，反映内容质量
      3. 时效性得分 (20%) — 7天内满分，30天内线性衰减，之后缓慢衰减
      4. 内容相关性 (15%) — 标题与搜索关键词的匹配度

    Args:
        video: 标准化后的视频信息字典
        keyword: 搜索关键词（用于相关性评分）

    Returns:
        float: 0-100 的综合评分
    """
    play_count = video.get('play_count', 0) or 0
    likes = video.get('likes', 0) or 0
    comments = video.get('comments', 0) or 0
    shares = video.get('shares', 0) or 0
    create_time = video.get('create_time', 0) or 0
    title = (video.get('title') or '').lower()
    keyword_lower = keyword.strip().lower() if keyword else ''

    # ================================================================
    # 1. 播放量得分 (35%) — 对数归一化
    # ================================================================
    # 播放量 1万 → ~30分, 10万 → ~50分, 100万 → ~70分, 1000万 → ~90分
    if play_count > 0:
        play_score = min(35.0, 35.0 * (math.log10(play_count) / math.log10(10_000_000)))
    else:
        play_score = 0.0

    # ================================================================
    # 2. 互动率得分 (30%) — 反映内容质量
    # ================================================================
    # 互动率 = (点赞 + 评论 + 分享) / 播放量
    # 互动率 5% → ~15分, 10% → ~22分, 20% → ~30分
    engagement_rate = (likes + comments + shares) / max(play_count, 1)
    if engagement_rate > 0:
        engagement_score = min(30.0, 30.0 * (engagement_rate / 0.20))
    else:
        engagement_score = 0.0

    # ================================================================
    # 3. 时效性得分 (20%) — 越新权重越高
    # ================================================================
    now = time.time()
    if create_time > 0:
        age_hours = (now - create_time) / 3600  # 视频发布距今小时数
        if age_hours <= 168:  # 7天内 → 满分
            time_score = 20.0
        elif age_hours <= 720:  # 30天内 → 线性衰减
            time_score = 20.0 * (1 - (age_hours - 168) / (720 - 168))
        elif age_hours <= 4320:  # 180天内 → 缓慢衰减
            time_score = 10.0 * (1 - (age_hours - 720) / (4320 - 720))
        else:  # 超过180天 → 最低分
            time_score = 2.0
    else:
        # 没有时间信息 → 给默认值
        time_score = 10.0

    # ================================================================
    # 4. 内容相关性 (15%) — 标题与搜索关键词匹配度
    # ================================================================
    if keyword_lower and title:
        # 检查关键词是否出现在标题中
        keyword_parts = keyword_lower.split()
        matched_count = sum(1 for part in keyword_parts if part in title)
        # 完全匹配 → 满分, 部分匹配 → 按比例, 不匹配 → 0
        if keyword_lower in title:
            relevance_score = 15.0
        elif matched_count > 0:
            relevance_score = 15.0 * (matched_count / len(keyword_parts))
        else:
            relevance_score = 0.0
    else:
        relevance_score = 7.5  # 没有关键词时给中间值

    total = play_score + engagement_score + time_score + relevance_score

    # 调试日志（仅当权重开启时打印）
    # print(f'[weight] id={video.get("id")} 播放={play_score:.1f} 互动={engagement_score:.1f} 时效={time_score:.1f} 相关={relevance_score:.1f} 总分={total:.1f}', flush=True)

    return total


def _sort_videos_by_weight(videos: List[Dict], keyword: str = '') -> List[Dict]:
    """
    按综合权重评分降序排列视频列表

    在每首歌视频上附加 weight_score 字段，方便前端展示。
    """
    for v in videos:
        v['weight_score'] = round(_calculate_weight_score(v, keyword), 2)
    videos.sort(key=lambda v: v.get('weight_score', 0), reverse=True)
    return videos


# =========================================================================
# 同步封装（兼容 batch_searcher 的同步调用）
# =========================================================================

def search_sync(keyword: str, count: int = 20, sort_type: str = 'top', publish_time: int = 0) -> Dict[str, Any]:
    """
    同步版本的搜索函数

    用于在非异步上下文中调用（如 batch_searcher 的同步接口）。
    内部使用 asyncio.run() 驱动异步 Playwright。
    """
    return asyncio.run(search_by_keyword(keyword, count, sort_type=sort_type, publish_time=publish_time))


# =========================================================================
# 服装类目工具函数
# =========================================================================

def list_categories() -> List[Dict[str, str]]:
    """列出所有预设服装类目（供前端渲染快捷按钮）"""
    return [
        {'key': k, 'label': v['label']}
        for k, v in GARMENT_CATEGORIES.items()
    ]


def get_category_keywords(category: str) -> List[str]:
    """获取指定服装类目的预设关键词列表"""
    cat = GARMENT_CATEGORIES.get(category)
    return cat['keywords'] if cat else []


def get_category_label(category: str) -> str:
    """获取指定服装类目的显示标签"""
    cat = GARMENT_CATEGORIES.get(category)
    return cat['label'] if cat else category


# =========================================================================
# 多关键词聚合搜索
# =========================================================================

def _get_related_keywords(keyword: str) -> List[str]:
    """
    获取与关键词相关的所有搜索词（用于多关键词聚合搜索）

    策略：
      1. 精确匹配预设类目 key → 返回该类目所有预设关键词
      2. 模糊匹配预设类目关键词 → 返回该类目所有预设关键词
      3. 都不匹配但关键词含多个词 → 返回 [原词, 子词1, 子词2, ...]
         （如 "summer dress outfit" → ["summer dress outfit", "summer", "dress", "outfit"]）
      4. 都不匹配且只有单个词 → 返回 [原词]
    """
    keyword_lower = keyword.strip().lower()
    if not keyword_lower:
        return [keyword.strip()]

    # 精确匹配类目 key
    if keyword_lower in GARMENT_CATEGORIES:
        return GARMENT_CATEGORIES[keyword_lower]['keywords']

    # 模糊匹配：检查关键词是否包含某个类目的标签或关键词
    for cat_key, cat_info in GARMENT_CATEGORIES.items():
        for kw in cat_info['keywords']:
            if keyword_lower in kw.lower() or kw.lower() in keyword_lower:
                return cat_info['keywords']

    # 都不匹配 → 自动拆分子词
    parts = keyword.strip().split()
    if len(parts) > 1:
        # 返回原词 + 所有子词（去重）
        result = [keyword.strip()]
        for p in parts:
            p_clean = p.strip().strip('.,!?;:()[]{}"\'')
            if p_clean and p_clean not in result:
                result.append(p_clean)
        logger.info(f'[searcher] 关键词不在预设类目中，自动拆分子词: {result}')
        return result

    return [keyword.strip()]


async def search_by_keywords_multi(keywords: List[str], count: int = 20, sort_type: str = 'top', publish_time: int = 0) -> Dict[str, Any]:
    """
    多关键词聚合搜索

    同时搜索多个相关关键词，合并去重后按综合权重评分排序。
    适用于需要大量数据的场景，比如用户设置了严格的筛选条件。

    Args:
        keywords: 关键词列表（如 ['dress outfit', 'summer dress', 'long dress']）
        count: 期望返回的视频数量
        sort_type: 排序方式，'top'=综合排序, 'latest'=最新发布
        publish_time: 发布时间筛选，0=不限, 7=最近一周, 30=最近一月, 365=最近一年

    Returns:
        dict: 与 search_by_keyword 返回格式一致
    """
    if not keywords:
        return {'status': 'error', 'message': '关键词列表不能为空', 'videos': []}

    logger.info(f'[multi_search] 多关键词聚合搜索: {keywords} | 目标 {count} 条')

    all_videos = []
    seen_ids = set()
    total_searched = 0
    errors = []

    # 每个关键词的搜索量：如果多个关键词，每个搜 count//len(keywords) 条
    per_keyword_count = max(10, count // len(keywords))

    for keyword in keywords:
        try:
            result = await search_by_keyword(keyword, per_keyword_count, sort_type=sort_type, publish_time=publish_time)
            if result.get('status') == 'success':
                videos = result.get('videos', [])
                total_searched += len(videos)
                for v in videos:
                    vid = v.get('id')
                    if vid and vid not in seen_ids:
                        seen_ids.add(vid)
                        all_videos.append(v)
                logger.info(f'[multi_search]   "{keyword}": {len(videos)} 条, 累计去重 {len(all_videos)} 条')
            else:
                err_msg = result.get('message', '未知错误')
                errors.append(f'"{keyword}": {err_msg}')
                logger.warning(f'[multi_search]   "{keyword}" 搜索失败: {err_msg}')
        except Exception as e:
            errors.append(f'"{keyword}": {str(e)}')
            logger.exception(f'[multi_search]   "{keyword}" 搜索异常: {e}')

    # 按综合权重评分排序（模仿 TikTok 综合排序）
    all_videos = _sort_videos_by_weight(all_videos, keywords[0] if keywords else '')

    final_videos = all_videos[:count]
    logger.info(f'[multi_search] 聚合完成: {len(keywords)} 个关键词, 共搜索 {total_searched} 条, 去重后 {len(all_videos)} 条, 返回 {len(final_videos)} 条')

    result = {
        'status': 'success' if final_videos else 'error',
        'videos': final_videos,
        'query': keywords[0],
        'total_raw': total_searched,
        'total_deduped': len(all_videos),
    }

    if errors:
        result['warnings'] = errors

    if not final_videos:
        result['message'] = '所有关键词搜索均未返回结果'

    return result