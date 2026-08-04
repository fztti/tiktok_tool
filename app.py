import os
import time
import uuid
import threading
from typing import Optional
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from backend.downloader import download_video_from_url, extract_audio
from backend.ai_engine import process_video_color_replacement
# 搬运去水印模块（P0）- 仅挂载路由，零侵入原换色逻辑
from backend.repost.router import router as repost_router
from backend.repost.batch_router import router as batch_router

app = FastAPI(title="TikTok 智能穿搭 AI 换色工作台 - Sakura Studio")

# 创建文件与静态资源目录绝对路径映射
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "storage")
STATIC_DIR = os.path.join(BASE_DIR, "static")
os.makedirs(FILES_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)

# 任务状态内存缓存
TASKS = {}

class DownloadRequest(BaseModel):
    url: str

class ProcessRequest(BaseModel):
    task_id: str
    target_hex: str
    garment_type: str = "upper"  # upper, lower, dress, all
    intensity: float = 0.85

# 显式定义根路由 '/'，确保浏览器访问 127.0.0.1:38000 绝对能正确返回 index.html
@app.get("/")
async def read_root():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if not os.path.exists(index_path):
        return JSONResponse(status_code=500, content={"error": f"找不到前端主页文件: {index_path}"})
    return FileResponse(index_path)

@app.post("/api/download_link")
async def download_link(req: DownloadRequest):
    """处理 TikTok/抖音/短视频 URL 下载解析"""
    if not req.url or not req.url.startswith("http"):
        raise HTTPException(status_code=400, detail="请输入正确的网络视频链接 (HTTP/HTTPS)")
        
    res = download_video_from_url(req.url, FILES_DIR)
    if res.get("status") != "success":
        raise HTTPException(status_code=400, detail=res.get("message", "视频下载失败"))
        
    task_id = res["task_id"]
    video_filename = os.path.basename(res["video_path"])
    
    TASKS[task_id] = {
        "task_id": task_id,
        "title": res.get("title", f"video_{task_id}"),
        "source_video": res["video_path"],
        "source_audio": res.get("audio_path"),
        "status": "ready",
        "progress": 0,
        "result_video": None,
        "error": None
    }
    
    return {
        "status": "success",
        "task_id": task_id,
        "title": TASKS[task_id]["title"],
        "preview_url": f"/storage/{video_filename}"
    }

@app.post("/api/upload_file")
async def upload_file(file: UploadFile = File(...)):
    """处理本地视频上传兜底机制"""
    task_id = str(uuid.uuid4())[:8]
    time_stamp = int(time.time())
    ext = file.filename.split(".")[-1] if "." in file.filename else "mp4"
    
    video_filename = f"local_video_{task_id}_{time_stamp}.{ext}"
    video_path = os.path.join(FILES_DIR, video_filename)
    
    with open(video_path, "wb") as f:
        content = await file.read()
        f.write(content)
        
    audio_path = os.path.join(FILES_DIR, f"local_audio_{task_id}_{time_stamp}.aac")
    has_audio = extract_audio(video_path, audio_path)
    
    TASKS[task_id] = {
        "task_id": task_id,
        "title": file.filename,
        "source_video": video_path,
        "source_audio": audio_path if has_audio else None,
        "status": "ready",
        "progress": 0,
        "result_video": None,
        "error": None
    }
    
    return {
        "status": "success",
        "task_id": task_id,
        "title": file.filename,
        "preview_url": f"/storage/{video_filename}"
    }

def run_color_replacement_thread(task_id: str, target_hex: str, garment_type: str, intensity: float):
    """在独立后台线程运行换色算法，实时更新进度"""
    task = TASKS.get(task_id)
    if not task:
        return
        
    task["status"] = "processing"
    task["progress"] = 5
    
    out_filename = f"result_{task_id}_{int(time.time())}.mp4"
    out_path = os.path.join(FILES_DIR, out_filename)
    
    def update_progress(p: int):
        task["progress"] = min(p, 99)
        
    try:
        res = process_video_color_replacement(
            video_path=task["source_video"],
            output_path=out_path,
            audio_path=task["source_audio"],
            target_hex=target_hex,
            garment_type=garment_type,
            intensity=intensity,
            progress_callback=update_progress
        )
        
        if res.get("status") == "success":
            task["status"] = "completed"
            task["progress"] = 100
            task["result_video"] = f"/storage/{out_filename}"
        else:
            task["status"] = "error"
            task["error"] = res.get("message", "处理失败")
    except Exception as e:
        task["status"] = "error"
        task["error"] = f"算法执行时遇到异常: {str(e)}"

@app.post("/api/start_color_change")
async def start_color_change(req: ProcessRequest):
    """启动 AI 物理光影换色异步任务"""
    if req.task_id not in TASKS:
        raise HTTPException(status_code=404, detail="无效的任务 ID，请先解析或上传视频")
        
    task = TASKS[req.task_id]
    if task["status"] == "processing":
        raise HTTPException(status_code=400, detail="该视频当前已经在处理中，请稍候")
        
    thread = threading.Thread(
        target=run_color_replacement_thread,
        args=(req.task_id, req.target_hex, req.garment_type, req.intensity),
        daemon=True
    )
    thread.start()
    
    return {"status": "started", "task_id": req.task_id}

@app.get("/api/task_status/{task_id}")
async def get_task_status(task_id: str):
    """获取当前视频换色的进度百分比和结果状态"""
    if task_id not in TASKS:
        raise HTTPException(status_code=404, detail="不存在的任务记录")
    return TASKS[task_id]

# 挂载搬运去水印模块路由（P0）- 与原换色路由 /api/* 完全隔离
app.include_router(repost_router)
# 挂载批量搬运模块路由 - 前缀 /api/batch，与单条搬运 /api/repost 隔离
app.include_router(batch_router)

# 挂载静态资源服务
app.mount("/storage", StaticFiles(directory=FILES_DIR), name="storage")
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    print("=========================================================================")
    print(" 🌟 [樱岛麻衣 - 专属 AI 穿搭智能换色工作台] 正在启动...")
    print(" 请在浏览器访问: http://127.0.0.1:38000")
    print("=========================================================================")
    uvicorn.run("app:app", host="127.0.0.1", port=38000, reload=False)
