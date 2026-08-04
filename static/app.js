// Sakura Studio 核心逻辑脚本
let currentTaskId = null;
let pollInterval = null;

// 切换标签页 (URL vs File)
function switchTab(type) {
    document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(content => content.classList.remove('active'));
    
    if (type === 'url') {
        document.getElementById('tabUrlBtn').classList.add('active');
        document.getElementById('urlTab').classList.add('active');
    } else {
        document.getElementById('tabFileBtn').classList.add('active');
        document.getElementById('fileTab').classList.add('active');
    }
}

// 颜色同步函数
function updateHexDisplay(val) {
    document.getElementById('hexInputDisplay').value = val.toUpperCase();
}

function updatePickerFromText(val) {
    if (/^#[0-9A-F]{6}$/i.test(val)) {
        document.getElementById('hexColorPicker').value = val;
    }
}

function applyPreset(hex) {
    document.getElementById('hexColorPicker').value = hex;
    document.getElementById('hexInputDisplay').value = hex.toUpperCase();
    
    // 产生点击波纹光效反馈
    const picker = document.querySelector('.color-picker-wrapper');
    picker.style.borderColor = hex;
    setTimeout(() => {
        picker.style.borderColor = 'rgba(255, 255, 255, 0.08)';
    }, 400);
}

// 选择衣物类型卡片高亮
function selectGarment(el) {
    document.querySelectorAll('.garment-selector .radio-card').forEach(card => {
        card.classList.remove('active');
    });
    el.closest('.radio-card').classList.add('active');
}

// 播放器加载视频
function loadSourceVideo(url, title) {
    const player = document.getElementById('sourceVideoPlayer');
    const empty = document.getElementById('sourceEmpty');
    
    player.src = url;
    player.style.display = 'block';
    empty.style.display = 'none';
    player.play().catch(() => {});
    
    document.getElementById('previewStatusText').innerText = `已载入: ${title}`;
    document.getElementById('startActionBtn').disabled = false;
    
    // 重置右侧渲染展示区
    document.getElementById('resultVideoPlayer').style.display = 'none';
    document.getElementById('resultEmpty').style.display = 'flex';
    document.getElementById('progressContainer').classList.add('hidden');
    document.getElementById('downloadBar').classList.add('hidden');
}

// 解析短视频 URL
async function parseVideoUrl() {
    const urlInput = document.getElementById('videoUrlInput').value.trim();
    if (!urlInput) {
        alert("学姐提醒：请先粘贴一个有效的 TikTok 或抖音视频链接哦！");
        return;
    }
    
    const btn = document.getElementById('parseUrlBtn');
    const spinner = document.getElementById('urlSpinner');
    
    btn.disabled = true;
    spinner.style.display = 'block';
    document.getElementById('previewStatusText').innerText = "正在无水印解析并提取源视频流，请稍候...";
    
    try {
        const response = await fetch('/api/download_link', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: urlInput })
        });
        
        const data = await response.json();
        if (!response.ok || data.status !== 'success') {
            throw new Error(data.detail || data.message || "解析失败");
        }
        
        currentTaskId = data.task_id;
        loadSourceVideo(data.preview_url, data.title);
    } catch (err) {
        alert(`❌ 解析下载失败: ${err.message}\n提示：如网络访问受限，您也可点击上面的文件夹切换为【拖拽本地上传】哦。`);
        document.getElementById('previewStatusText').innerText = "解析遇到一点问题，请重试或上传本地文件。";
    } finally {
        btn.disabled = false;
        spinner.style.display = 'none';
    }
}

// 拖拽本地文件上传
async function handleFileUpload(event) {
    const file = event.target.files[0];
    if (!file) return;
    
    if (file.size > 200 * 1024 * 1024) {
        alert("为了朋友的电脑不卡顿，上传视频文件请控制在 200MB 以内哦！");
        return;
    }
    
    const formData = new FormData();
    formData.append('file', file);
    
    document.getElementById('previewStatusText').innerText = `正在读取并上传本地视频 [${file.name}]...`;
    
    try {
        const response = await fetch('/api/upload_file', {
            method: 'POST',
            body: formData
        });
        
        const data = await response.json();
        if (!response.ok || data.status !== 'success') {
            throw new Error(data.detail || "文件上传解析异常");
        }
        
        currentTaskId = data.task_id;
        loadSourceVideo(data.preview_url, data.title);
    } catch (err) {
        alert(`❌ 上传报错: ${err.message}`);
    }
}

// 启动 AI 物理光影换色
async function startColorReplacement() {
    if (!currentTaskId) {
        alert("请先载入视频素材再开始处理哦。");
        return;
    }
    
    const hex = document.getElementById('hexInputDisplay').value;
    const garment = document.querySelector('input[name="garmentType"]:checked').value;
    const intensity = parseFloat(document.getElementById('intensitySlider').value);
    
    const btn = document.getElementById('startActionBtn');
    btn.disabled = true;
    btn.innerHTML = `<span>⚡ AI 光影重绘运算中...</span>`;
    
    document.getElementById('progressContainer').classList.remove('hidden');
    document.getElementById('downloadBar').classList.add('hidden');
    document.getElementById('progressFill').style.width = '5%';
    document.getElementById('progressPct').innerText = '5%';
    document.getElementById('progressStepLabel').innerText = '正在执行 Mediapipe 语义分割与背景剥离...';
    
    try {
        const response = await fetch('/api/start_color_change', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                task_id: currentTaskId,
                target_hex: hex,
                garment_type: garment,
                intensity: intensity
            })
        });
        
        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.detail || "启动任务失败");
        }
        
        // 开启定时轮询任务状态
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(pollTaskStatus, 800);
        
    } catch (err) {
        alert(`❌ 启动换色错误: ${err.message}`);
        resetBtnState();
    }
}

// 轮询后台处理进度
async function pollTaskStatus() {
    if (!currentTaskId) return;
    
    try {
        const response = await fetch(`/api/task_status/${currentTaskId}`);
        const data = await response.json();
        
        const pct = data.progress || 0;
        document.getElementById('progressFill').style.width = `${pct}%`;
        document.getElementById('progressPct').innerText = `${pct}%`;
        
        if (pct < 40) {
            document.getElementById('progressStepLabel').innerText = '正在计算帧间时序记忆跟踪 (避免闪烁)...';
        } else if (pct < 80) {
            document.getElementById('progressStepLabel').innerText = '正在进行 CIELAB 物理亮度锁定与调色渲染...';
        } else if (pct < 100) {
            document.getElementById('progressStepLabel').innerText = '正在用 FFmpeg 管道合成原始背景音频与高光帧...';
        }
        
        if (data.status === 'completed') {
            clearInterval(pollInterval);
            document.getElementById('progressFill').style.width = '100%';
            document.getElementById('progressPct').innerText = '100%';
            document.getElementById('progressStepLabel').innerText = '✨ 换色渲染完全竣工！';
            
            // 展示右侧结果视频
            const resPlayer = document.getElementById('resultVideoPlayer');
            const resEmpty = document.getElementById('resultEmpty');
            resPlayer.src = data.result_video;
            resPlayer.style.display = 'block';
            resEmpty.style.display = 'none';
            resPlayer.play().catch(() => {});
            
            // 启用下载按钮
            const dlBar = document.getElementById('downloadBar');
            const dlBtn = document.getElementById('downloadBtn');
            dlBtn.href = data.result_video;
            dlBtn.setAttribute('download', `Retargeted_${data.title.replace(/[^a-zA-Z0-9_\-]/g, '')}.mp4`);
            dlBar.classList.remove('hidden');
            
            resetBtnState();
            document.getElementById('previewStatusText').innerText = "处理完毕，请比对光影并保存成片！";
            
        } else if (data.status === 'error') {
            clearInterval(pollInterval);
            alert(`⚠️ AI 换色中断: ${data.error || "发生了未知异常"}`);
            resetBtnState();
            document.getElementById('progressContainer').classList.add('hidden');
        }
        
    } catch (err) {
        console.error("查询任务进度报错:", err);
    }
}

function resetBtnState() {
    const btn = document.getElementById('startActionBtn');
    btn.disabled = false;
    btn.innerHTML = `<span>⚡ 启动一键 AI 物理光影换色</span>`;
}
