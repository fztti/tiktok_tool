# 搬运去水印模块 — 代码审查与优化建议

> 审查人：樱岛麻衣  
> 审查范围：`backend/repost/` 核心模块 + `watermark_remover.py` v7.0  
> 审查日期：2026-08-05

---

## 目录

1. [P0 — 性能瓶颈：IOPaint 全帧提取策略](#p0--性能瓶颈iopaint-全帧提取策略)
2. [P0 — 代码重复：get_ffmpeg_exe 三处重复定义](#p0--代码重复get_ffmpeg_exe-三处重复定义)
3. [P1 — IOPaint 命令查找机制脆弱](#p1--iopaint-命令查找机制脆弱)
4. [P1 — parser.py 视频下载逻辑重复](#p1--parserpy-视频下载逻辑重复)
5. [P1 — parser.py import 位置不规范](#p1--parserpy-import-位置不规范)
6. [P2 — router.py 缺少统一配置层](#p2--routerpy-缺少统一配置层)
7. [P2 — 无帧缓存机制，重复提取浪费 IO](#p2--无帧缓存机制重复提取浪费-io)
8. [P2 — 全局使用 print 而非 logging](#p2--全局使用-print-而非-logging)
9. [P3 — 路径穿越风险](#p3--路径穿越风险)
10. [P3 — 前端 SSE 重连机制缺失](#p3--前端-sse-重连机制缺失)
11. [P3 — batch_downloader 闭包陷阱](#p3--batch_downloader-闭包陷阱)

---

## P0 — 性能瓶颈：IOPaint 全帧提取策略

### 问题

当前 `remove_watermark_iopaint` 的处理流程：

```
ffmpeg 提取全部帧为 PNG → iopaint run 逐帧修复 → ffmpeg 重新编码
```

**性能分析（以 30fps × 60s = 1800 帧为例）：**

| 阶段 | 耗时估算 | 说明 |
|------|----------|------|
| 提取帧为 PNG | ~30s | 1800 帧 × 720p，每帧 ~200KB，总 ~360MB |
| IOPaint 修复 | **~120min** | CPU 模式下每帧 ~4s，1800 × 4s = 7200s |
| 重新编码 | ~60s | 从 PNG 重新编码为 H.264 |
| **总计** | **~2 小时** | 完全不可接受 |

### 建议

**方案 A（推荐，改动最小）：关键帧 + ROI 裁剪**

只提取水印区域的帧，而非全帧：

```python
# 只提取水印区域，大幅减少 IOPaint 处理面积
# 同时降低帧率到 5fps，水印在连续帧中变化极小
extract_cmd = [
    ffmpeg_exe, "-y",
    "-i", video_path,
    "-vf", f"fps=5,crop={crop_w}:{crop_h}:{crop_x}:{crop_y}",
    os.path.join(frames_dir, "%08d.png"),
]
```

处理后通过 `overlay` 滤镜将修复后的 ROI 贴回原视频。

**方案 B（中期，效果更好）：使用 IOPaint Python API**

避免 CLI 子进程通信开销，直接调用：

```python
from iopaint import LaMa
model = LaMa(device="cpu")
model.load_model()

for frame in frames:
    repaired = model(frame, mask)
```

**方案 C（长期）：MAT / ZITS 模型**

对于复杂背景，LAMA 可能不够。IOPaint 支持 MAT 和 ZITS 模型，效果更好但更慢。

---

## P0 — 代码重复：get_ffmpeg_exe 三处重复定义

### 问题

`get_ffmpeg_exe()` 在三个文件中独立实现，逻辑完全一致：

| 文件 | 行数 |
|------|------|
| `backend/downloader.py` | 3 行 |
| `backend/repost/normalizer.py` | 5 行 |
| `backend/repost/watermark_remover.py` | 5 行 |

### 建议

提取到公共工具模块 `backend/utils.py`：

```python
# backend/utils.py
import imageio_ffmpeg

def get_ffmpeg_exe() -> str:
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"
```

然后在各处统一 `from backend.utils import get_ffmpeg_exe`。

---

## P1 — IOPaint 命令查找机制脆弱

### 问题

```python
# watermark_remover.py:58-64
scripts_paths = [
    os.path.expanduser("~\\AppData\\Roaming\\Python\\Python312\\Scripts\\iopaint.exe"),
    os.path.expanduser("~\\AppData\\Roaming\\Python\\Python311\\Scripts\\iopaint.exe"),
    os.path.expanduser("~\\AppData\\Roaming\\Python\\Python310\\Scripts\\iopaint.exe"),
]
```

硬编码了 Python 3.10/3.11/3.12 的路径，但可能还有 Python 3.9、3.13 等。

### 建议

```python
def _get_iopaint_cmd() -> str:
    # 方法 1: 用 shutil.which 搜索 PATH
    cmd = shutil.which("iopaint")
    if cmd:
        return cmd

    # 方法 2: 用 sys.executable 动态构造
    return f"{sys.executable} -m iopaint"
```

---

## P1 — parser.py 视频下载逻辑重复

### 问题

`_parse_via_tikwm()` 和 `_parse_via_alternative_apis()` 中的视频下载代码完全一致：

```python
# 重复出现在 parser.py:192-205 和 parser.py:307-320
dl_resp = requests.get(play_url, stream=True, timeout=60, headers={...})
if dl_resp.status_code != 200:
    return {...}
with open(video_path, 'wb') as f:
    for chunk in dl_resp.iter_content(chunk_size=8192):
        if chunk:
            f.write(chunk)
```

### 建议

提取为公用函数：

```python
def _download_video_file(url: str, output_path: str, timeout: int = 60) -> dict:
    """下载视频文件到本地，返回 {status, file_size, message}"""
    ...
```

---

## P1 — parser.py import 位置不规范

### 问题

多处使用 `import sys as _sys` 在函数内部（`_parse_via_tikwm` 第 120 行，`_parse_via_alternative_apis` 第 270 行），违反 PEP 8 规范。且 `_sys` 命名暗示私有，但只是为了防止与 `sys` 模块冲突。

### 建议

将 `import sys` 放在文件顶部，直接使用 `sys.stderr`。

---

## P2 — router.py 缺少统一配置层

### 问题

`_storage_dir()` 使用 `os.path.dirname` 三次向上跳获取项目根目录：

```python
# router.py:336
base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
```

这种方式非常脆弱，如果文件移动位置就会出错。

### 建议

```python
# backend/config.py
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORAGE_DIR = os.path.join(BASE_DIR, "storage")
```

或者使用环境变量：

```python
STORAGE_DIR = os.environ.get("REPOST_STORAGE_DIR", os.path.join(BASE_DIR, "storage"))
```

---

## P2 — 无帧缓存机制，重复提取浪费 IO

### 问题

每次调用 `remove_watermark_iopaint` 都重新提取所有帧。如果同一个视频被多次处理（如调整参数重试），会重复提取。

### 建议

使用视频文件的 `mtime` + `size` 作为缓存键：

```python
def _get_frame_cache_key(video_path: str) -> str:
    stat = os.stat(video_path)
    return f"{video_path}_{stat.st_mtime}_{stat.st_size}"
```

如果缓存目录存在且匹配，跳过提取步骤。

---

## P2 — 全局使用 print 而非 logging

### 问题

所有日志输出都是 `print(f"[xxx] ...", flush=True)` 或 `print(..., file=_sys.stderr, flush=True)`，缺乏：
- 日志级别（DEBUG / INFO / WARNING / ERROR）
- 文件持久化
- 轮转归档

### 建议

```python
# backend/utils.py
import logging

logging.basicConfig(
    level=logging.INFO,
    format="[%(name)s] %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("repost.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("repost")
```

---

## P3 — 路径穿越风险

### 问题

`router.py` 中 `result_video` 直接返回 `/storage/{filename}`，如果 filename 包含 `../` 可能导致路径穿越。虽然 `filename` 目前由系统生成，但上传接口的 `file.filename` 来自用户输入。

### 建议

```python
# router.py upload 接口
safe_filename = os.path.basename(file.filename)  # 去除路径
ext = safe_filename.split('.')[-1] if '.' in safe_filename else 'mp4'
video_filename = f'repost_upload_{task_id}_{timestamp}.{ext}'
```

---

## P3 — 前端 SSE 重连机制缺失

### 问题

批量下载页面使用 SSE 接收进度更新，但如果连接中断（如网络波动），前端不会自动重连。

### 建议

在 `EventSource` 中添加 `onerror` 重连逻辑：

```javascript
function connectSSE(url) {
    const es = new EventSource(url);
    es.onerror = () => {
        es.close();
        setTimeout(() => connectSSE(url), 3000); // 3s 后重连
    };
    return es;
}
```

---

## P3 — batch_downloader 闭包陷阱

### 问题

```python
# batch_downloader.py:180
progress_callback=lambda p: video.__setitem__('progress', p),
```

`lambda` 捕获的是 `video` 变量的引用，而非当前值。在循环 + 多线程环境下，理论上存在闭包陷阱。当前实现中 `as_completed` 逐个处理所以问题不大，但写法不够健壮。

### 建议

```python
def _make_progress_callback(video):
    return lambda p: video.__setitem__('progress', p)

# 使用
progress_callback=_make_progress_callback(video),
```

---

## 优先级汇总

| 优先级 | 问题 | 影响 | 建议工作量 |
|--------|------|------|-----------|
| **P0** | IOPaint 全帧提取性能瓶颈 | 处理 60s 视频需 ~2h | 2-3h |
| **P0** | get_ffmpeg_exe 三处重复 | 维护负担，修改需改三处 | 0.5h |
| **P1** | IOPaint 命令查找脆弱 | 换 Python 版本可能无法找到 | 0.5h |
| **P1** | parser.py 视频下载重复 | 代码冗余 | 1h |
| **P1** | parser.py import 不规范 | 违反 PEP 8 | 0.5h |
| **P2** | 缺少统一配置层 | 路径硬编码 | 1h |
| **P2** | 无帧缓存机制 | 重复提取浪费 IO | 1h |
| **P2** | 使用 print 而非 logging | 无日志级别和持久化 | 1h |
| **P3** | 路径穿越风险 | 安全漏洞 | 0.5h |
| **P3** | SSE 重连缺失 | 网络波动导致进度丢失 | 0.5h |
| **P3** | 闭包陷阱 | 潜在 Bug | 0.5h |