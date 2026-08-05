// =========================================================================
// Sakura Studio - 搬运去水印工作台前端逻辑
// P0 流程：解析链接 → 展示源视频信息 → 启动去水印+转码 → 轮询进度 → 下载
// =========================================================================

let currentTaskId = null;
let pollInterval = null;
let pollRetryCount = 0;
const POLL_MAX_RETRIES = 5;

// ---------------------------------------------------------------------
// UI 交互：Tab 切换（链接 vs 本地上传）
// ---------------------------------------------------------------------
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

// 监听 URL 输入，有内容时显示"用浏览器打开"按钮
document.addEventListener('DOMContentLoaded', () => {
    const urlInput = document.getElementById('videoUrlInput');
    const browserOpenBtn = document.getElementById('browserOpenBtn');
    if (urlInput && browserOpenBtn) {
        urlInput.addEventListener('input', () => {
            const hasUrl = urlInput.value.trim().length > 10;
            browserOpenBtn.style.display = hasUrl ? 'inline-block' : 'none';
        });
    }
});

// 用浏览器打开 TikTok 视频页面（辅助下载）
function openInBrowser() {
    const url = document.getElementById('videoUrlInput').value.trim();
    if (!url) {
        alert('请先粘贴 TikTok 链接');
        return;
    }
    // 在新标签页打开，用户可以右键保存视频
    window.open(url, '_blank');
    alert('已在浏览器打开视频页面。\n\n请右键视频 →【视频另存为】保存 MP4，然后切换到【本地上传】Tab 拖入上传。');
}

// ---------------------------------------------------------------------
// UI 交互：去水印强度选择
// ---------------------------------------------------------------------
function selectWatermarkMode(el) {
    document.querySelectorAll('.option-group .radio-card').forEach(card => {
        if (card.dataset.wm !== undefined) {
            card.classList.remove('active');
        }
    });
    el.closest('.radio-card').classList.add('active');
}

// 尺寸预设选择
function selectSizePreset(el) {
    document.querySelectorAll('#sizePresetGroup .radio-card').forEach(card => {
        card.classList.remove('active');
    });
    el.closest('.radio-card').classList.add('active');
}

// 转码开关联动尺寸预设区
document.addEventListener('DOMContentLoaded', () => {
    const normalizeToggle = document.getElementById('normalizeToggle');
    const sizeGroup = document.getElementById('sizePresetGroup');
    const toggleSizeGroup = () => {
        sizeGroup.style.opacity = normalizeToggle.checked ? '1' : '0.4';
        sizeGroup.style.pointerEvents = normalizeToggle.checked ? 'auto' : 'none';
    };
    normalizeToggle.addEventListener('change', toggleSizeGroup);
    toggleSizeGroup();
});

// ---------------------------------------------------------------------
// 步骤 1：解析链接（L1 无水印源下载）
// ---------------------------------------------------------------------
async function parseVideoUrl() {
    const urlInput = document.getElementById('videoUrlInput').value.trim();
    if (!urlInput) {
        alert('学姐提醒：请先粘贴一个 TikTok / 抖音 / 小红书等短视频链接哦！');
        return;
    }

    const btn = document.getElementById('parseUrlBtn');
    const spinner = document.getElementById('urlSpinner');

    btn.disabled = true;
    spinner.style.display = 'block';
    document.getElementById('previewStatusText').innerText = '正在无水印解析并下载源视频，请稍候...';

    try {
        const preferWatermarked = document.getElementById('preferWatermarkedToggle').checked;
        const response = await fetch('/api/repost/parse', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: urlInput, prefer_watermarked: preferWatermarked })
        });

        const data = await response.json();
        if (!response.ok || data.status !== 'success') {
            throw new Error(data.detail || data.message || '解析失败');
        }

        currentTaskId = data.task_id;
        renderVideoInfo(data);
        loadSourceVideo(data.preview_url, data.title);
        document.getElementById('startActionBtn').disabled = false;
    } catch (err) {
        const errMsg = err.message || '';
        let hint = '请确认链接可公开访问。';
        // 针对 TikTok 反爬报错给出具体建议
        if (errMsg.includes('Unexpected response') || errMsg.includes('webpage request')) {
            hint = 'TikTok 反爬拦截了解析请求。\n💡 建议：切换到【📁 拖拽/上传本地视频】Tab，自行下载视频后上传，同样可以测试 L2 去水印效果。';
        }
        alert(`❌ 解析下载失败: ${errMsg}\n\n${hint}`);
        document.getElementById('previewStatusText').innerText = '解析遇到问题，可改用本地上传。';
    } finally {
        btn.disabled = false;
        spinner.style.display = 'none';
    }
}

// ---------------------------------------------------------------------
// 本地视频上传兜底入口
// ---------------------------------------------------------------------
async function handleFileUpload(event) {
    const file = event.target.files[0];
    if (!file) return;

    if (file.size > 200 * 1024 * 1024) {
        alert('为了处理流畅，上传视频文件请控制在 200MB 以内哦！');
        return;
    }

    const formData = new FormData();
    formData.append('file', file);

    document.getElementById('previewStatusText').innerText = `正在上传本地视频 [${file.name}]...`;

    try {
        const response = await fetch('/api/repost/upload', {
            method: 'POST',
            body: formData
        });

        const data = await response.json();
        if (!response.ok || data.status !== 'success') {
            throw new Error(data.detail || '文件上传异常');
        }

        currentTaskId = data.task_id;
        renderVideoInfo(data);
        loadSourceVideo(data.preview_url, data.title);
        document.getElementById('startActionBtn').disabled = false;
    } catch (err) {
        alert(`❌ 上传报错: ${err.message}`);
        document.getElementById('previewStatusText').innerText = '上传失败，请重试。';
    }
}

// 渲染视频信息卡
function renderVideoInfo(data) {
    document.getElementById('videoInfoCard').classList.remove('hidden');
    document.getElementById('infoTitle').innerText = data.title || '—';

    const platformMap = {
        tiktok: 'TikTok', douyin: '抖音', xiaohongshu: '小红书',
        instagram: 'Instagram', youtube: 'YouTube', upload: '本地上传', unknown: '未知'
    };
    document.getElementById('infoPlatform').innerText = platformMap[data.platform] || data.platform;
    document.getElementById('infoUploader').innerText = data.uploader || '—';
    document.getElementById('infoDuration').innerText = formatDuration(data.duration);
    document.getElementById('infoResolution').innerText =
        data.width && data.height ? `${data.width}×${data.height}` : '—';

    const riskEl = document.getElementById('infoWatermarkRisk');
    if (data.has_watermark_risk) {
        riskEl.innerText = '疑似存在';
        riskEl.style.color = '#ffaa00';
    } else {
        riskEl.innerText = '低风险';
        riskEl.style.color = '#00ff88';
    }

    // 缩略图
    const thumbEl = document.getElementById('infoThumb');
    if (data.thumbnail) {
        thumbEl.innerHTML = `<img src="${data.thumbnail}" alt="缩略图" onerror="this.parentElement.innerHTML='<span class=\\'empty-icon\\'>🎬</span>'">`;
    }
}

function formatDuration(sec) {
    if (!sec || sec <= 0) return '—';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
}

function loadSourceVideo(url, title) {
    const player = document.getElementById('sourceVideoPlayer');
    const empty = document.getElementById('sourceEmpty');

    player.src = url;
    player.style.display = 'block';
    empty.style.display = 'none';
    player.play().catch(() => {});

    document.getElementById('previewStatusText').innerText = `已载入源视频: ${title}`;
    // 重置右侧结果区
    document.getElementById('resultVideoPlayer').style.display = 'none';
    document.getElementById('resultEmpty').style.display = 'flex';
    document.getElementById('progressContainer').classList.add('hidden');
    document.getElementById('downloadBar').classList.add('hidden');
}

// ---------------------------------------------------------------------
// 步骤 2：启动搬运去水印流水线
// ---------------------------------------------------------------------
async function startRepost() {
    if (!currentTaskId) {
        alert('请先解析链接载入源视频。');
        return;
    }

    const watermarkMode = document.querySelector('input[name="watermarkMode"]:checked').value;
    const doNormalize = document.getElementById('normalizeToggle').checked;
    const sizeVal = document.querySelector('input[name="sizePreset"]:checked').value.split(',');
    const targetWidth = parseInt(sizeVal[0], 10) || 0;
    const targetHeight = parseInt(sizeVal[1], 10) || 0;

    const btn = document.getElementById('startActionBtn');
    btn.disabled = true;
    btn.innerHTML = '<span>🚀 搬运去水印处理中...</span>';

    document.getElementById('progressContainer').classList.remove('hidden');
    document.getElementById('downloadBar').classList.add('hidden');
    document.getElementById('progressFill').style.width = '5%';
    document.getElementById('progressPct').innerText = '5%';
    document.getElementById('progressStepLabel').innerText = '正在启动 L1 + L2 去水印流水线...';

    try {
        const response = await fetch('/api/repost/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                task_id: currentTaskId,
                watermark_mode: watermarkMode,
                do_normalize: doNormalize,
                target_width: targetWidth,
                target_height: targetHeight
            })
        });

        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.detail || '启动任务失败');
        }

        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(pollTaskStatus, 800);
        pollRetryCount = 0;
    } catch (err) {
        alert(`❌ 启动搬运失败: ${err.message}`);
        resetBtnState();
    }
}

// ---------------------------------------------------------------------
// 步骤 3：轮询任务进度
// ---------------------------------------------------------------------
async function pollTaskStatus() {
    if (!currentTaskId) return;

    try {
        const response = await fetch(`/api/repost/status/${currentTaskId}`);
        // 重置重试计数（成功响应）
        pollRetryCount = 0;

        const data = await response.json();

        const pct = data.progress || 0;
        document.getElementById('progressFill').style.width = `${pct}%`;
        document.getElementById('progressPct').innerText = `${pct}%`;

        const stepLabel = document.getElementById('progressStepLabel');
        if (pct < 20) {
            stepLabel.innerText = '正在初始化搬运流水线...';
        } else if (pct < 60) {
            stepLabel.innerText = '正在执行 L2 FFmpeg delogo 角标水印擦除...';
        } else if (pct < 95) {
            stepLabel.innerText = '正在执行 H.264 + AAC 转码标准化...';
        } else if (pct < 100) {
            stepLabel.innerText = '正在写入最终成片与 faststart 索引...';
        }

        if (data.status === 'completed') {
            clearInterval(pollInterval);
            document.getElementById('progressFill').style.width = '100%';
            document.getElementById('progressPct').innerText = '100%';
            stepLabel.innerText = '✨ 搬运去水印完成！';

            const resPlayer = document.getElementById('resultVideoPlayer');
            const resEmpty = document.getElementById('resultEmpty');
            resPlayer.src = data.result_video;
            resPlayer.style.display = 'block';
            resEmpty.style.display = 'none';
            resPlayer.play().catch(() => {});

            const dlBar = document.getElementById('downloadBar');
            const dlBtn = document.getElementById('downloadBtn');
            dlBtn.href = data.result_video;
            const safeName = (data.title || 'repost').replace(/[^a-zA-Z0-9_\-]/g, '').slice(0, 40);
            dlBtn.setAttribute('download', `Repost_${safeName}.mp4`);

            const msgText = document.getElementById('successMsgText');
            if (data.error) {
                msgText.innerText = `搬运完成（L2 提示: ${data.error}，已回退 L1 结果）`;
            } else {
                msgText.innerText = '搬运去水印完成！L1 无水印源 + L2 角标擦除 + H.264 标准化。';
            }
            dlBar.classList.remove('hidden');

            resetBtnState();
            document.getElementById('previewStatusText').innerText = '搬运完成，请预览并保存成片！';
        } else if (data.status === 'error') {
            clearInterval(pollInterval);
            alert(`⚠️ 搬运中断: ${data.error || '未知异常'}`);
            resetBtnState();
            document.getElementById('progressContainer').classList.add('hidden');
        }
    } catch (err) {
        pollRetryCount++;
        console.error(`查询任务进度报错 (第 ${pollRetryCount} 次):`, err);

        if (pollRetryCount >= POLL_MAX_RETRIES) {
            // 超过最大重试次数，停止轮询并提示用户
            clearInterval(pollInterval);
            const stepLabel = document.getElementById('progressStepLabel');
            stepLabel.innerText = '⚠️ 连接服务器失败，请检查服务是否运行正常';
            alert(`学姐提醒：与服务器连接中断（已重试 ${POLL_MAX_RETRIES} 次），请刷新页面重试。`);
            resetBtnState();
        }
    }
}

function resetBtnState() {
    const btn = document.getElementById('startActionBtn');
    btn.disabled = false;
    btn.innerHTML = '<span>🚀 启动一键搬运去水印</span>';
}
