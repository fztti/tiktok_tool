"""
链接解析模块 - 多策略无水印源提取

解析策略（按优先级）:
  1. tikwm 第三方 API（TikTok 专用，最稳定，同时返回无水印+带水印 URL）
  2. Playwright 浏览器直接下载（更可靠，直接从 TikTok 源站获取）
  3. yt-dlp（通用兜底，支持抖音/小红书/Reels/Shorts 等）

设计原则：策略间完全解耦，单点失败不影响整体可用性。
"""
import os
import time
import uuid
import threading
import requests
from typing import Dict, Any

from yt_dlp import YoutubeDL

from tiktok_config import PLAYWRIGHT_BROWSERS_PATH, PROXY_URL


# =========================================================================
# tikwm 全局请求限流器
# tikwm 免费版限制 1 request/second，使用线程锁保证间隔 >= 1.2s
# =========================================================================
_tikwm_lock = threading.Lock()
_tikwm_last_request_time = 0.0
_TIKWM_MIN_INTERVAL = 1.2  # 秒，留 0.2s 余量


# =========================================================================
# Playwright 下载器并发控制
# 浏览器实例很重（~300MB/个），限制最多 1 个并发实例
# =========================================================================
_playwright_semaphore = threading.Semaphore(1)


# yt-dlp 提取器参数预设
EXTRACTOR_ARGS = {
    "tiktok": {"download_addr": "1"},
    "douyin": {"download_addr": "1"},
}


def parse_and_download(url: str, output_dir: str, prefer_watermarked: bool = False) -> Dict[str, Any]:
    """
    解析链接并下载视频源

    Args:
        url: 视频 URL（TikTok/抖音/小红书/Reels/Shorts 等）
        output_dir: 输出目录
        prefer_watermarked: 是否优先下载带水印版本（用于测试 L2 去水印效果）

    Returns:
        dict: {
            status, task_id, title, duration, width, height,
            video_path, thumbnail, uploader, platform, has_watermark_risk
        }
    """
    platform = _detect_platform(url, '')

    # TikTok 链接优先走 tikwm API（最快，但部分视频可能没有缓存）
    if platform == 'tiktok':
        res = _parse_via_tikwm(url, output_dir, prefer_watermarked)
        if res.get('status') == 'success':
            return res

        # tikwm 失败 → 备用 API 源轮询
        res_alt = _parse_via_alternative_apis(url, output_dir)
        if res_alt.get('status') == 'success':
            return res_alt

        # 备用 API 也失败 → Playwright 浏览器直接下载
        res_pw = _parse_via_playwright(url, output_dir)
        if res_pw.get('status') == 'success':
            return res_pw

        # Playwright 也失败 → yt-dlp 兜底（最后尝试）
        res_ydl = _parse_via_ytdlp(url, output_dir)
        if res_ydl.get('status') == 'success':
            return res_ydl

        # 所有策略都失败，返回最友好的错误
        errors = []
        if res.get('message'):
            errors.append(f"tikwm: {res['message']}")
        if res_alt.get('message'):
            errors.append(f"alt_api: {res_alt['message']}")
        if res_pw.get('message'):
            errors.append(f"playwright: {res_pw['message']}")
        if res_ydl.get('message'):
            errors.append(f"yt-dlp: {res_ydl['message']}")
        combined = ' | '.join(errors) if errors else '所有解析策略均失败'
        return {
            'status': 'error',
            'message': f'链接解析失败（{combined}）。建议：切换到【本地上传】Tab，自行下载视频后上传。'
        }

    # 非 TikTok 平台直接走 yt-dlp
    return _parse_via_ytdlp(url, output_dir)


def _parse_via_tikwm(url: str, output_dir: str, prefer_watermarked: bool = False) -> Dict[str, Any]:
    """
    通过 tikwm 第三方 API 解析 TikTok 视频

    优势：
      - 不依赖 yt-dlp 网页提取器，绕过 TikTok 反爬
      - 同时返回无水印(play)和带水印(wmplay)URL
      - 返回完整元数据（标题/作者/时长/封面）

    Args:
        prefer_watermarked: 是否优先下载带水印版本（用于测试 L2 去水印效果）
    """
    os.makedirs(output_dir, exist_ok=True)
    task_id = str(uuid.uuid4())[:8]
    timestamp = int(time.time())

    import sys as _sys
    try:
        # 获取全局限流锁，确保 tikwm 请求间隔 >= 1.2s
        with _tikwm_lock:
            global _tikwm_last_request_time
            elapsed = time.time() - _tikwm_last_request_time
            if elapsed < _TIKWM_MIN_INTERVAL:
                wait_time = _TIKWM_MIN_INTERVAL - elapsed
                print(f"[tikwm] 限流等待 {wait_time:.1f}s...", file=_sys.stderr, flush=True)
                time.sleep(wait_time)
            _tikwm_last_request_time = time.time()

            # 尝试多个 tikwm 镜像，防止单点故障
            api_urls = [
                'https://www.tikwm.com/api/',
                'https://tikwm.com/api/',
            ]
            data = None
            last_err = None
            for api_url in api_urls:
                try:
                    print(f"[tikwm] 尝试请求: {api_url}", file=_sys.stderr, flush=True)
                    resp = requests.post(api_url, data={'url': url}, timeout=15)
                    data = resp.json()
                    print(f"[tikwm] HTTP {resp.status_code}, code={data.get('code')}, msg={data.get('msg','')}", file=_sys.stderr, flush=True)
                    if data.get('code') == 0 and data.get('data'):
                        break  # 成功
                    last_err = f"code={data.get('code')}, msg={data.get('msg','')}"
                    data = None
                except Exception as e:
                    last_err = str(e)
                    print(f"[tikwm] 请求失败: {last_err}", file=_sys.stderr, flush=True)
                    data = None

        if not data or not data.get('data'):
            return {
                'status': 'error',
                'message': f"tikwm 所有镜像均失败: {last_err}"
            }

        d = data['data']
        title = d.get('title', f'tiktok_{task_id}') or f'tiktok_{task_id}'
        duration = d.get('duration', 0) or 0
        # tikwm 的宽高字段可能缺失，从 play URL 下载后再由 normalizer 探测
        width = d.get('width', 0) or 0
        height = d.get('height', 0) or 0
        author_info = d.get('author', {}) or {}
        uploader = author_info.get('nickname') or author_info.get('unique_id', '')
        thumbnail = d.get('cover') or d.get('origin_cover', '')

        # tikwm 同时返回无水印(play)和带水印(wmplay)URL
        play_url_raw = d.get('play') or ''
        wmplay_url = d.get('wmplay') or ''

        # 根据 prefer_watermarked 选择下载源
        if prefer_watermarked and wmplay_url:
            play_url = wmplay_url
            has_watermark_risk = True
        else:
            play_url = play_url_raw or wmplay_url
            has_watermark_risk = False

        if not play_url:
            return {
                'status': 'error',
                'message': 'tikwm 未返回可下载的视频 URL'
            }

        # 下载视频文件
        video_filename = f'repost_src_{task_id}_{timestamp}.mp4'
        video_path = os.path.join(output_dir, video_filename)

        dl_resp = requests.get(play_url, stream=True, timeout=60, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        if dl_resp.status_code != 200:
            return {
                'status': 'error',
                'message': f'视频下载失败: HTTP {dl_resp.status_code}'
            }

        with open(video_path, 'wb') as f:
            for chunk in dl_resp.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

        return {
            'status': 'success',
            'task_id': task_id,
            'title': title,
            'duration': duration,
            'width': width,
            'height': height,
            'video_path': video_path,
            'thumbnail': thumbnail,
            'uploader': uploader,
            'platform': 'tiktok',
            'has_watermark_risk': has_watermark_risk,
        }

    except requests.exceptions.Timeout:
        print("[tikwm] 请求超时", file=_sys.stderr, flush=True)
        return {'status': 'error', 'message': 'tikwm API 请求超时，请稍后重试'}
    except Exception as e:
        print(f"[tikwm] 外层异常: {str(e)}", file=_sys.stderr, flush=True)
        return {'status': 'error', 'message': f'tikwm 解析异常: {str(e)}'}


# =========================================================================
# 备用 API 源轮询（当 tikwm 不可用时，尝试多个第三方 API）
# 每个源都有独立的请求超时和限流，互不影响
# =========================================================================

_ALTERNATIVE_API_URLS = [
    # tiktokio.com — 免费 API，返回无水印 URL
    {
        'url': 'https://tiktokio.com/api/v1/tiktok/',
        'method': 'POST',
        'headers': {'Content-Type': 'application/x-www-form-urlencoded'},
        'data': lambda u: f'url={u}&hd=1',
        'parse': lambda d: d.get('data', {}).get('play', '') or d.get('data', {}).get('wmplay', ''),
        'title_field': lambda d: d.get('data', {}).get('title', ''),
        'author_field': lambda d: d.get('data', {}).get('author', {}).get('nickname', '') if isinstance(d.get('data', {}).get('author'), dict) else '',
        'cover_field': lambda d: d.get('data', {}).get('cover', '') or d.get('data', {}).get('origin_cover', ''),
    },
    # snaptik.app — 另一个免费 API
    {
        'url': 'https://snaptik.app/api/v2/',
        'method': 'POST',
        'headers': {'Content-Type': 'application/x-www-form-urlencoded'},
        'data': lambda u: f'url={u}',
        'parse': lambda d: d.get('data', {}).get('play', '') or d.get('data', {}).get('download', '') or '',
        'title_field': lambda d: d.get('data', {}).get('title', ''),
        'author_field': lambda d: d.get('data', {}).get('author', {}).get('nickname', '') if isinstance(d.get('data', {}).get('author'), dict) else '',
        'cover_field': lambda d: d.get('data', {}).get('cover', '') or '',
    },
]


def _parse_via_alternative_apis(url: str, output_dir: str) -> Dict[str, Any]:
    """
    通过备用 API 源轮询解析 TikTok 视频

    当 tikwm 不可用时，依次尝试多个第三方 API。
    每个 API 都有独立的请求超时，单点失败不影响后续尝试。
    """
    os.makedirs(output_dir, exist_ok=True)
    task_id = str(uuid.uuid4())[:8]
    timestamp = int(time.time())

    import sys as _sys

    for api_cfg in _ALTERNATIVE_API_URLS:
        try:
            api_name = api_cfg['url'].split('/')[2]
            print(f"[alt_api] 尝试请求: {api_name}", file=_sys.stderr, flush=True)

            resp = requests.post(
                api_cfg['url'],
                data=api_cfg['data'](url),
                headers=api_cfg['headers'],
                timeout=15,
            )

            if resp.status_code != 200:
                print(f"[alt_api] {api_name} HTTP {resp.status_code}", file=_sys.stderr, flush=True)
                continue

            data = resp.json()
            if not data or not data.get('data'):
                print(f"[alt_api] {api_name} 返回空数据", file=_sys.stderr, flush=True)
                continue

            d = data['data']
            play_url = api_cfg['parse'](data)
            if not play_url:
                print(f"[alt_api] {api_name} 未返回视频 URL", file=_sys.stderr, flush=True)
                continue

            title = api_cfg['title_field'](data) or f'tiktok_{task_id}'
            uploader = api_cfg['author_field'](data) or ''
            thumbnail = api_cfg['cover_field'](data) or ''

            # 下载视频文件
            video_filename = f'repost_src_{task_id}_{timestamp}.mp4'
            video_path = os.path.join(output_dir, video_filename)

            dl_resp = requests.get(play_url, stream=True, timeout=60, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            })
            if dl_resp.status_code != 200:
                print(f"[alt_api] {api_name} 视频下载失败: HTTP {dl_resp.status_code}", file=_sys.stderr, flush=True)
                continue

            with open(video_path, 'wb') as f:
                for chunk in dl_resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)

            file_size = os.path.getsize(video_path)
            print(f"[alt_api] {api_name} 成功下载: {file_size} bytes", file=_sys.stderr, flush=True)

            return {
                'status': 'success',
                'task_id': task_id,
                'title': title,
                'duration': 0,
                'width': 0,
                'height': 0,
                'video_path': video_path,
                'thumbnail': thumbnail,
                'uploader': uploader,
                'platform': 'tiktok',
                'has_watermark_risk': True,
            }

        except requests.exceptions.Timeout:
            print(f"[alt_api] {api_cfg['url'].split('/')[2]} 请求超时", file=_sys.stderr, flush=True)
            continue
        except Exception as e:
            print(f"[alt_api] {api_cfg['url'].split('/')[2]} 异常: {e}", file=_sys.stderr, flush=True)
            continue

    return {
        'status': 'error',
        'message': '所有备用 API 均失败',
    }


# =========================================================================
# 策略 2: Playwright 浏览器直接下载
# =========================================================================

def _parse_via_playwright(url: str, output_dir: str) -> Dict[str, Any]:
    """
    通过 Playwright 浏览器直接下载 TikTok 视频（第二策略）

    当 tikwm 无法解析时使用。Playwright 驱动 Chromium 打开 TikTok 视频页面，
    从页面中提取视频源 URL 并下载。

    原理：
      1. 启动 Chromium 浏览器（无头模式）
      2. 导航到 TikTok 视频页面
      3. 拦截网络响应中的视频文件（.mp4）
      4. 从 video 元素提取视频源 URL（兜底）
      5. 从页面 JavaScript 数据中提取（最后兜底）
      6. 下载视频文件

    优点：
      - 不依赖任何第三方 API
      - 直接从 TikTok 源站获取
      - 原始视频质量

    缺点：
      - 每次需要启动浏览器，速度较慢（~5-10s/次）
      - 受 TikTok 反爬机制影响
      - 使用信号量限制并发，批量下载时可能排队
    """
    # 使用信号量限制并发，避免同时启动多个浏览器
    acquired = _playwright_semaphore.acquire(timeout=120)
    if not acquired:
        print(f"[playwright] 获取信号量超时（120s），跳过", file=_sys.stderr, flush=True)
        return {'status': 'error', 'message': 'Playwright 下载器繁忙，请稍后重试'}

    try:
        return _do_playwright_download(url, output_dir, task_id='', timestamp=0)
    finally:
        _playwright_semaphore.release()


def _do_playwright_download(url: str, output_dir: str, _task_id: str = '', _timestamp: int = 0) -> Dict[str, Any]:
    """实际执行 Playwright 视频下载（已持有信号量锁）"""
    import asyncio
    from playwright.async_api import async_playwright

    os.makedirs(output_dir, exist_ok=True)
    task_id = str(uuid.uuid4())[:8]
    timestamp = int(time.time())

    # 这些变量会在异步协程中被赋值
    extracted_info = {}


    async def _run():
        nonlocal extracted_info

        async with async_playwright() as p:
            # 构建启动参数
            launch_kwargs = {
                'headless': True,
                'args': [
                    '--no-sandbox',
                    '--disable-blink-features=AutomationControlled',
                    '--disable-dev-shm-usage',
                    '--hide-scrollbars',
                    '--mute-audio',
                    '--disable-gpu',
                ],
            }

            # 如果配置了自定义 Playwright 浏览器路径
            if PLAYWRIGHT_BROWSERS_PATH and os.path.isdir(PLAYWRIGHT_BROWSERS_PATH):
                os.environ['PLAYWRIGHT_BROWSERS_PATH'] = PLAYWRIGHT_BROWSERS_PATH

            print(f"[playwright] 启动浏览器...", file=_sys.stderr, flush=True)
            browser = await p.chromium.launch(**launch_kwargs)

            try:
                # 创建浏览器上下文（模拟真实用户环境）
                context_kwargs = {
                    'user_agent': (
                        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/125.0.0.0 Safari/537.36'
                    ),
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

                # 设置代理
                if PROXY_URL:
                    context_kwargs['proxy'] = {'server': PROXY_URL}
                    print(f"[playwright] 使用代理: {PROXY_URL}", file=_sys.stderr, flush=True)

                context = await browser.new_context(**context_kwargs)
                page = await context.new_page()

                # 注入反检测脚本（与 searcher 保持一致）
                await context.add_init_script("""
                    Object.defineProperty(navigator, 'webdriver', {
                        get: () => undefined, configurable: true,
                    });
                    window.chrome = {
                        runtime: { connect: () => {}, sendMessage: () => {}, onMessage: { addListener: () => {} }, onConnect: { addListener: () => {} } },
                        loadTimes: () => {}, csi: () => {}, app: { isInstalled: false },
                    };
                    Object.defineProperty(navigator, 'plugins', {
                        get: () => [
                            { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
                            { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
                            { name: 'Native Client', filename: 'internal-nacl-plugin' },
                        ], configurable: true,
                    });
                    Object.defineProperty(navigator, 'languages', {
                        get: () => ['en-US', 'en'], configurable: true,
                    });
                    Object.defineProperty(navigator, 'platform', {
                        get: () => 'Win32', configurable: true,
                    });
                """)

                # ============================================================
                # 拦截视频网络响应
                # ============================================================
                video_urls = []

                async def on_response(response):
                    resp_url = response.url
                    # TikTok 视频 CDN 通常包含 .mp4 或 /video/
                    if '.mp4' in resp_url or '/video/' in resp_url:
                        content_type = response.headers.get('content-type', '')
                        if any(t in content_type for t in ['video', 'mp4', 'octet-stream']):
                            video_urls.append(resp_url)
                            print(f"[playwright] 拦截到视频响应: {resp_url[:120]}", file=_sys.stderr, flush=True)

                page.on('response', on_response)

                # ============================================================
                # 导航到 TikTok 视频页面
                # ============================================================
                print(f"[playwright] 导航到视频页面: {url[:80]}...", file=_sys.stderr, flush=True)
                try:
                    await page.goto(url, wait_until='networkidle', timeout=30000)
                    # 等待视频元素加载
                    await page.wait_for_timeout(3000)
                except Exception as e:
                    print(f"[playwright] 导航警告: {e}", file=_sys.stderr, flush=True)
                    await page.wait_for_timeout(5000)

                # ============================================================
                # 提取视频源 URL（多策略）
                # ============================================================
                final_video_url = None

                # 策略 1: 从拦截的网络响应中获取
                if video_urls:
                    # 优先选择非 blob 的 URL
                    for vu in video_urls:
                        if not vu.startswith('blob:'):
                            final_video_url = vu
                            break
                    if not final_video_url:
                        final_video_url = video_urls[0]

                # 策略 2: 从 video 元素提取
                if not final_video_url:
                    print(f"[playwright] 尝试从 video 元素提取...", file=_sys.stderr, flush=True)
                    final_video_url = await page.evaluate("""() => {
                        const v = document.querySelector('video');
                        if (!v) return '';
                        // 优先取 src
                        if (v.src && !v.src.startsWith('blob:')) return v.src;
                        // 取 source 子元素
                        const source = v.querySelector('source');
                        if (source && source.src && !source.src.startsWith('blob:')) return source.src;
                        // 取 data-src 属性
                        if (v.dataset && v.dataset.src) return v.dataset.src;
                        return '';
                    }""")

                # 策略 3: 从页面 script 数据中提取
                if not final_video_url:
                    print(f"[playwright] 尝试从页面 script 数据提取...", file=_sys.stderr, flush=True)
                    final_video_url = await page.evaluate("""() => {
                        const scripts = document.querySelectorAll('script');
                        for (const s of scripts) {
                            const text = s.textContent || '';
                            // 查找 video 相关的 URL 模式
                            const m = text.match(/https?:\\/\\/[^"']+?\\.(mp4|mov|avi)[^"']*/);
                            if (m) return m[0];
                            // 查找 playAddr 或 downloadAddr 字段
                            const m2 = text.match(/"(?:playAddr|downloadAddr|videoUrl|srcUrl)"\\s*:\\s*"([^"]+)"/);
                            if (m2) return m2[1].replace(/\\\\u002F/g, '/');
                        }
                        return '';
                    }""")

                # 提取元数据
                metadata = await page.evaluate("""() => {
                    const v = document.querySelector('video');
                    return {
                        title: document.title || '',
                        duration: v ? (v.duration || 0) : 0,
                        poster: v ? (v.poster || '') : '',
                    };
                }""")

                if not final_video_url:
                    print(f"[playwright] 未能提取到视频源 URL", file=_sys.stderr, flush=True)
                    return

                extracted_info = {
                    'video_url': final_video_url,
                    'title': (metadata.get('title') or '').replace(' - TikTok', '').strip() or '',
                    'duration': int(metadata.get('duration', 0)),
                    'thumbnail': metadata.get('poster', '') or '',
                }
                print(f"[playwright] 成功提取视频 URL: {final_video_url[:100]}...", file=_sys.stderr, flush=True)

            finally:
                await browser.close()
                print(f"[playwright] 浏览器已关闭", file=_sys.stderr, flush=True)


    # 执行异步下载流程
    try:
        asyncio.run(_run())
    except Exception as e:
        print(f"[playwright] 异步执行异常: {e}", file=_sys.stderr, flush=True)
        return {'status': 'error', 'message': f'Playwright 浏览器异常: {str(e)}'}

    if not extracted_info or not extracted_info.get('video_url'):
        return {'status': 'error', 'message': 'Playwright 未能提取到视频源 URL'}

    video_url = extracted_info['video_url']

    # 下载视频文件
    video_filename = f'repost_src_{task_id}_{timestamp}.mp4'
    video_path = os.path.join(output_dir, video_filename)

    try:
        print(f"[playwright] 开始下载视频...", file=_sys.stderr, flush=True)
        dl_resp = requests.get(video_url, stream=True, timeout=120, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'https://www.tiktok.com/',
        })
        if dl_resp.status_code != 200:
            return {
                'status': 'error',
                'message': f'Playwright 视频下载失败: HTTP {dl_resp.status_code}'
            }

        with open(video_path, 'wb') as f:
            for chunk in dl_resp.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)

        file_size = os.path.getsize(video_path)
        print(f"[playwright] 下载完成: {video_path} ({file_size} bytes)", file=_sys.stderr, flush=True)

        return {
            'status': 'success',
            'task_id': task_id,
            'title': extracted_info.get('title', '') or f'tiktok_{task_id}',
            'duration': extracted_info.get('duration', 0),
            'width': 0,
            'height': 0,
            'video_path': video_path,
            'thumbnail': extracted_info.get('thumbnail', ''),
            'uploader': '',
            'platform': 'tiktok',
            'has_watermark_risk': True,  # 直接从源站下载，可能带水印
        }

    except requests.exceptions.Timeout:
        print(f"[playwright] 下载超时", file=_sys.stderr, flush=True)
        return {'status': 'error', 'message': 'Playwright 视频下载超时'}
    except Exception as e:
        print(f"[playwright] 下载异常: {e}", file=_sys.stderr, flush=True)
        return {'status': 'error', 'message': f'Playwright 视频下载异常: {str(e)}'}


def _parse_via_ytdlp(url: str, output_dir: str) -> Dict[str, Any]:
    """通过 yt-dlp 解析下载（通用兜底，支持抖音/小红书/Reels/Shorts）"""
    os.makedirs(output_dir, exist_ok=True)
    task_id = str(uuid.uuid4())[:8]
    timestamp = int(time.time())
    out_tmpl = os.path.join(output_dir, f"repost_src_{task_id}_{timestamp}.%(ext)s")

    ydl_opts = {
        'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        'outtmpl': out_tmpl,
        'noplaylist': True,
        'quiet': True,
        'no_warnings': True,
        'extractor_args': EXTRACTOR_ARGS,
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/122.0.0.0 Safari/537.36'
            )
        },
    }

    try:
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            if not os.path.exists(filename):
                for f in os.listdir(output_dir):
                    if f.startswith(f"repost_src_{task_id}"):
                        filename = os.path.join(output_dir, f)
                        break

            title = info.get('title', f'repost_{task_id}')
            duration = info.get('duration', 0) or 0
            width = info.get('width', 0) or 0
            height = info.get('height', 0) or 0
            uploader = info.get('uploader') or info.get('channel') or ''
            thumbnail = info.get('thumbnail', '')
            extractor_key = (info.get('extractor_key') or '').lower()
            platform = _detect_platform(url, extractor_key)

            return {
                'status': 'success',
                'task_id': task_id,
                'title': title,
                'duration': duration,
                'width': width,
                'height': height,
                'video_path': filename,
                'thumbnail': thumbnail,
                'uploader': uploader,
                'platform': platform,
                'has_watermark_risk': platform in ('tiktok', 'douyin'),
            }
    except Exception as e:
        return {
            'status': 'error',
            'message': f'链接解析失败: {str(e)}'
        }


def _detect_platform(url: str, extractor_key: str) -> str:
    """根据 URL 和提取器标识识别源平台"""
    u = url.lower()
    k = extractor_key
    if 'tiktok' in u or 'tiktok' in k:
        return 'tiktok'
    if 'douyin' in u or 'iesdouyin' in u or 'douyin' in k:
        return 'douyin'
    if 'xiaohongshu' in u or 'xhslink' in u or 'xiaohongshu' in k:
        return 'xiaohongshu'
    if 'instagram' in u or 'instagram' in k or 'reels' in u:
        return 'instagram'
    if 'youtube' in u or 'youtube' in k or 'shorts' in u:
        return 'youtube'
    return 'unknown'


def is_supported_video_url(url: str) -> bool:
    """
    前置校验：判断 URL 是否为支持的短视频平台链接

    避免把内网地址、登录页等无效链接丢给 yt-dlp 导致无意义报错。
    """
    u = url.lower()
    supported_domains = [
        'tiktok.com', 'douyin.com', 'iesdouyin.com',
        'xiaohongshu.com', 'xhslink.com',
        'instagram.com', 'instagr.am',
        'youtube.com', 'youtu.be', 'youtube.com/shorts',
    ]
    return any(domain in u for domain in supported_domains)
