// =========================================================================
// Sakura Studio - 批量搬运工作台前端逻辑 v2.0
// 流程：搜索 → 展示结果 → 勾选 → 批量下载 → SSE 进度 → ZIP 导出
// 搜索引擎：Playwright 浏览器自动化（零配置，无需 ms_token）
// =========================================================================

let currentBatchTaskId = null;
let searchResults = [];
let eventSource = null;

// ---------------------------------------------------------------------
// 初始化：加载分类预设
// ---------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', () => {
    loadCategories();
    // 回车触发搜索
    document.getElementById('searchInput').addEventListener('keypress', (e) => {
        if (e.key === 'Enter') doSearch();
    });
});

async function loadCategories() {
    try {
        const res = await fetch('/api/batch/categories');
        const data = await res.json();
        if (data.status === 'success') {
            renderCategories(data.categories);
        }
    } catch (err) {
        console.error('加载分类失败:', err);
    }
}

function renderCategories(categories) {
    const container = document.getElementById('categoryPresets');
    container.innerHTML = categories.map(cat => `
        <button class="category-chip" onclick="selectCategory(this, '${cat.key}')">
            ${cat.label}
        </button>
    `).join('');
}

function selectCategory(el, categoryKey) {
    // 切换高亮
    document.querySelectorAll('.category-chip').forEach(c => c.classList.remove('active'));
    el.classList.add('active');

    // 填充关键词到搜索框
    const keywordMap = {
        'dress': 'dress outfit',
        'tshirt': 'tshirt outfit',
        'jacket': 'jacket outfit',
        'pants': 'pants outfit',
        'skirt': 'skirt outfit',
        'hoodie': 'hoodie outfit',
        'shirt': 'shirt outfit',
        'shorts': 'shorts outfit',
    };
    document.getElementById('searchInput').value = keywordMap[categoryKey] || '';
}

// ---------------------------------------------------------------------
// 去水印强度选择
// ---------------------------------------------------------------------
function selectWatermarkMode(el) {
    document.querySelectorAll('.option-group .radio-card').forEach(card => {
        if (card.dataset.wm !== undefined) {
            card.classList.remove('active');
        }
    });
    el.closest('.radio-card').classList.add('active');
}

// ---------------------------------------------------------------------
// 筛选面板折叠/展开
// ---------------------------------------------------------------------
function toggleFilterPanel() {
    const panel = document.getElementById('filterPanel');
    const icon = document.getElementById('filterToggleIcon');
    panel.classList.toggle('hidden');
    icon.textContent = panel.classList.contains('hidden') ? '' : '';
}

// ---------------------------------------------------------------------
// 步骤 1：搜索 TikTok 视频（Playwright 浏览器自动化引擎）
// ---------------------------------------------------------------------
async function doSearch() {
    const query = document.getElementById('searchInput').value.trim();
    if (!query) {
        alert('学姐提醒：请输入搜索关键词哦！');
        return;
    }

    const count = parseInt(document.getElementById('countSelect').value, 10);

    // 读取筛选参数
    const minPlayCount = parseInt(document.getElementById('minPlayCount').value, 10);
    const minLikes = parseInt(document.getElementById('minLikes').value, 10);
    const maxDuration = parseInt(document.getElementById('durationFilter').value, 10);
    const sortBy = document.getElementById('sortBy').value;
    const sortType = document.getElementById('sortType').value;
    const publishTime = parseInt(document.getElementById('publishTime').value, 10);

    const btn = document.getElementById('searchBtn');
    btn.disabled = true;
    btn.innerHTML = '<span class="loading-spinner"></span> 搜索中...';

    document.getElementById('resultsStatusText').innerText = `正在搜索 "${query}"...`;

    try {
        const res = await fetch('/api/batch/search', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query, count, min_play_count: minPlayCount, min_likes: minLikes, max_duration: maxDuration, sort_by: sortBy, sort_type: sortType, publish_time: publishTime })
        });
        const data = await res.json();

        if (data.status === 'success') {
            currentBatchTaskId = data.task_id;
            searchResults = data.videos || [];
            renderResults(searchResults);
            document.getElementById('startBatchBtn').disabled = false;

            // 如果返回数量少于请求数量，提示用户
            const cacheHint = data.from_cache ? '（缓存结果）' : '';
            if (searchResults.length < count) {
                document.getElementById('resultsStatusText').innerText =
                    `搜索完成，请求 ${count} 条，实际返回 ${searchResults.length} 条（TikTok 搜索结果有限）${cacheHint}`;
            } else {
                document.getElementById('resultsStatusText').innerText =
                    `搜索完成，共 ${searchResults.length} 条结果 ${cacheHint}`;
            }
        } else {
            // 搜索失败
            document.getElementById('resultsStatusText').innerText = '搜索失败';

            const errorHtml = `
                <div class="empty-results">
                    <div class="empty-icon" style="font-size:32px;opacity:0.3;">⚠️</div>
                    <p>搜索出错：${escapeHtml(data.message || '未知错误')}</p>
                    <p style="font-size:12px;color:var(--text-secondary);margin-top:12px;line-height:1.6;">
                        💡 可能的原因：<br>
                        &nbsp;&nbsp;• 网络环境无法访问 TikTok（需要代理）<br>
                        &nbsp;&nbsp;• TikTok 临时限流，请稍后重试<br>
                        &nbsp;&nbsp;• Playwright 浏览器未安装（运行 <code>python -m playwright install chromium</code>）
                    </p>
                </div>
            `;
            document.getElementById('resultsList').innerHTML = errorHtml;
            document.getElementById('selectAllBar').classList.add('hidden');
        }
    } catch (err) {
        alert(`搜索请求异常: ${err.message}`);
        document.getElementById('resultsStatusText').innerText = '搜索异常';
    } finally {
        btn.disabled = false;
        btn.innerHTML = '<span>搜索</span>';
    }
}

// ---------------------------------------------------------------------
// 渲染搜索结果列表
// ---------------------------------------------------------------------
function renderResults(videos) {
    const list = document.getElementById('resultsList');
    const empty = document.getElementById('emptyResults');
    const selectAllBar = document.getElementById('selectAllBar');

    if (!videos || videos.length === 0) {
        list.innerHTML = '<div class="empty-results"><div class="empty-icon">📦</div><p>没有搜索到结果</p></div>';
        selectAllBar.classList.add('hidden');
        return;
    }

    selectAllBar.classList.remove('hidden');
    const selectAllCheckbox = document.getElementById('selectAllCheckbox');
    selectAllCheckbox.checked = true;
    selectAllCheckbox.indeterminate = false;

    list.innerHTML = videos.map((v, i) => {
        const thumb = v.thumbnail
            ? `<img src="${v.thumbnail}" alt="缩略图" onerror="this.parentElement.innerHTML='<span class=\\'placeholder\\'>🎬</span>'">`
            : `<span class="placeholder"></span>`;
        const duration = v.duration > 0 ? formatDuration(v.duration) : '—';
        const playCount = v.play_count > 0 ? formatCount(v.play_count) : '';
        const likes = v.likes > 0 ? `❤ ${formatCount(v.likes)}` : '';
        const timeAgo = v.create_time > 0 ? formatTimeAgo(v.create_time) : '';
        const weightHint = v.weight_score ? `⚡ ${v.weight_score.toFixed(0)}` : '';

        return `
            <div class="video-item selected" id="videoItem_${i}" data-id="${v.id}">
                <input type="checkbox" class="video-checkbox" checked onchange="toggleSelect(${i}, this.checked)">
                <div class="video-thumb">${thumb}</div>
                <div class="video-info">
                    <div class="video-title">${escapeHtml(v.title || '无标题')}</div>
                    <div class="video-meta">
                        <span>👤 ${escapeHtml(v.author || '—')}</span>
                        <span>⏱ ${duration}</span>
                        ${playCount ? `<span>▶ ${playCount}</span>` : ''}
                        ${likes ? `<span>${likes}</span>` : ''}
                        ${timeAgo ? `<span class="time-badge">🕐 ${timeAgo}</span>` : ''}
                        ${weightHint ? `<span class="weight-badge">${weightHint}</span>` : ''}
                    </div>
                    <div class="video-status" id="videoStatus_${i}">
                        <span class="video-status-badge status-pending">待下载</span>
                    </div>
                    <div class="mini-progress hidden" id="miniProgress_${i}">
                        <div class="mini-progress-fill" style="width:0%"></div>
                    </div>
                </div>
            </div>
        `;
    }).join('');

    updateBatchStats();
}

function formatDuration(sec) {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
}

function formatCount(n) {
    if (n >= 1000000) return (n / 1000000).toFixed(1) + 'M';
    if (n >= 1000) return (n / 1000).toFixed(1) + 'K';
    return n.toString();
}

/**
 * 将 Unix 时间戳（秒）格式化为"X天前"的可读字符串
 */
function formatTimeAgo(unixTs) {
    const now = Math.floor(Date.now() / 1000);
    const diff = now - unixTs;
    if (diff < 0) return '刚刚';
    const minutes = Math.floor(diff / 60);
    if (minutes < 1) return '刚刚';
    if (minutes < 60) return `${minutes}分钟前`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours}小时前`;
    const days = Math.floor(hours / 24);
    if (days < 30) return `${days}天前`;
    const months = Math.floor(days / 30);
    if (months < 12) return `${months}个月前`;
    return `${Math.floor(months / 12)}年前`;
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}

// ---------------------------------------------------------------------
// 勾选/全选
// ---------------------------------------------------------------------
function toggleSelectAll(checked) {
    document.querySelectorAll('.video-checkbox').forEach(cb => {
        cb.checked = checked;
    });
    document.querySelectorAll('.video-item').forEach(item => {
        if (checked) {
            item.classList.add('selected');
        } else {
            item.classList.remove('selected');
        }
    });
    updateBatchStats();
}

function toggleSelect(index, checked) {
    const item = document.getElementById(`videoItem_${index}`);
    if (checked) {
        item.classList.add('selected');
    } else {
        item.classList.remove('selected');
    }
    updateBatchStats();
}

function updateBatchStats() {
    const total = searchResults.length;
    const selected = document.querySelectorAll('.video-checkbox:checked').length;
    document.getElementById('batchStats').innerText = `共 ${total} 条，已选 ${selected} 条`;
}

// ---------------------------------------------------------------------
// 步骤 2：启动批量下载
// ---------------------------------------------------------------------
async function startBatchDownload() {
    if (!currentBatchTaskId) {
        alert('请先搜索视频');
        return;
    }

    // 收集选中的视频 ID
    const selectedIds = [];
    document.querySelectorAll('.video-checkbox').forEach((cb, i) => {
        if (cb.checked) {
            selectedIds.push(searchResults[i].id);
        }
    });

    if (selectedIds.length === 0) {
        alert('请至少选择一个视频');
        return;
    }

    const watermarkMode = document.querySelector('input[name="watermarkMode"]:checked').value;
    const doNormalize = document.getElementById('normalizeToggle').checked;

    const btn = document.getElementById('startBatchBtn');
    btn.disabled = true;
    btn.innerHTML = '<span class="loading-spinner"></span> 下载中...';

    document.getElementById('batchProgress').classList.remove('hidden');
    document.getElementById('exportBar').classList.add('hidden');

    try {
        const res = await fetch('/api/batch/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                task_id: currentBatchTaskId,
                selected_ids: selectedIds,
                watermark_mode: watermarkMode,
                do_normalize: doNormalize,
                target_width: 0,
                target_height: 0,
            })
        });
        const data = await res.json();

        if (!res.ok) {
            throw new Error(data.detail || '启动失败');
        }

        // 启动 SSE 监听进度
        startSSEStream(currentBatchTaskId);
    } catch (err) {
        alert(`启动批量下载失败: ${err.message}`);
        btn.disabled = false;
        btn.innerHTML = '<span>🚀 启动批量下载</span>';
    }
}

// ---------------------------------------------------------------------
// 步骤 3：SSE 实时进度监听
// ---------------------------------------------------------------------
function startSSEStream(taskId) {
    if (eventSource) {
        eventSource.close();
    }

    eventSource = new EventSource(`/api/batch/stream/${taskId}`);

    eventSource.onmessage = (event) => {
        const data = JSON.parse(event.data);
        updateProgressUI(data);

        if (data.status === 'completed' || data.status === 'partial' || data.status === 'error') {
            eventSource.close();
            eventSource = null;
            onBatchComplete(data);
        }
    };

    eventSource.onerror = () => {
        // SSE 断开后降级为轮询
        console.warn('SSE 连接断开，降级为轮询');
        if (eventSource) {
            eventSource.close();
            eventSource = null;
        }
        startPolling(taskId);
    };
}

function startPolling(taskId) {
    const pollInterval = setInterval(async () => {
        try {
            const res = await fetch(`/api/batch/status/${taskId}`);
            const data = await res.json();
            updateProgressUI(data);

            if (data.status === 'completed' || data.status === 'partial' || data.status === 'error') {
                clearInterval(pollInterval);
                onBatchComplete(data);
            }
        } catch (err) {
            console.error('轮询失败:', err);
        }
    }, 1000);
}

function updateProgressUI(data) {
    // 整体进度
    const pct = data.progress || 0;
    document.getElementById('batchProgressFill').style.width = `${pct}%`;
    document.getElementById('batchProgressPct').innerText = `${pct}%`;

    const label = document.getElementById('batchProgressLabel');
    const completed = data.completed_count || 0;
    const errors = data.error_count || 0;
    const total = data.total || 0;

    if (data.status === 'downloading') {
        label.innerText = `正在下载... ${completed}/${total} 完成，${errors} 失败`;
    } else if (data.status === 'completed') {
        label.innerText = `✨ 全部完成！${completed}/${total}`;
    } else if (data.status === 'partial') {
        label.innerText = `⚠️ 部分完成 ${completed}/${total}（${errors} 个失败）`;
    } else if (data.status === 'error') {
        label.innerText = `❌ 下载失败`;
    }

    // 每个视频的进度
    if (data.videos) {
        data.videos.forEach((v, i) => {
            updateVideoStatus(i, v);
        });
    }
}

function updateVideoStatus(index, video) {
    const statusEl = document.getElementById(`videoStatus_${index}`);
    const progressEl = document.getElementById(`miniProgress_${index}`);
    const itemEl = document.getElementById(`videoItem_${index}`);

    if (!statusEl) return;

    // 移除旧的状态类
    itemEl.classList.remove('downloading', 'completed', 'error');

    let badge = '';
    let showProgress = false;
    let progressWidth = 0;

    switch (video.status) {
        case 'pending':
            badge = '<span class="video-status-badge status-pending">待下载</span>';
            break;
        case 'downloading':
            badge = '<span class="video-status-badge status-downloading">下载中</span>';
            showProgress = true;
            progressWidth = video.progress || 0;
            itemEl.classList.add('downloading');
            break;
        case 'completed':
            badge = '<span class="video-status-badge status-completed">✓ 完成</span>';
            showProgress = true;
            progressWidth = 100;
            itemEl.classList.add('completed');
            break;
        case 'error':
            badge = `<span class="video-status-badge status-error">✗ 失败</span>`;
            itemEl.classList.add('error');
            break;
        case 'skipped':
            badge = '<span class="video-status-badge status-skipped">已跳过</span>';
            break;
    }

    statusEl.innerHTML = badge;

    if (showProgress) {
        progressEl.classList.remove('hidden');
        const fill = progressEl.querySelector('.mini-progress-fill');
        fill.style.width = `${progressWidth}%`;
        if (video.status === 'completed') {
            fill.classList.add('complete');
        }
    }
}

function onBatchComplete(data) {
    const btn = document.getElementById('startBatchBtn');
    btn.disabled = false;
    btn.innerHTML = '<span>🚀 启动批量下载</span>';

    // 显示导出按钮
    if (data.status === 'completed' || data.status === 'partial') {
        const exportBar = document.getElementById('exportBar');
        exportBar.classList.remove('hidden');

        // ZIP 导出
        const zipBtn = document.getElementById('zipExportBtn');
        zipBtn.href = `/api/batch/export/${currentBatchTaskId}`;
        zipBtn.onclick = async (e) => {
            e.preventDefault();
            await exportZip(currentBatchTaskId);
        };

        // CSV 导出
        const csvBtn = document.getElementById('csvExportBtn');
        csvBtn.href = `/api/batch/export_csv/${currentBatchTaskId}`;
    }

    document.getElementById('resultsStatusText').innerText =
        data.status === 'completed' ? `全部完成！${data.completed_count} 个视频` :
        data.status === 'partial' ? `部分完成 ${data.completed_count}/${data.total}（${data.error_count} 个失败）` :
        '下载失败';
}

// ---------------------------------------------------------------------
// 步骤 4：ZIP 导出
// ---------------------------------------------------------------------
async function exportZip(taskId) {
    const zipBtn = document.getElementById('zipExportBtn');
    zipBtn.innerHTML = '<span class="loading-spinner"></span> 打包中...';

    try {
        const res = await fetch(`/api/batch/export/${taskId}`, { method: 'POST' });
        const data = await res.json();

        if (data.status === 'success') {
            // 触发下载
            const a = document.createElement('a');
            a.href = data.export_url;
            a.download = `batch_${taskId}.zip`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
        } else {
            alert(`导出失败: ${data.detail || '未知错误'}`);
        }
    } catch (err) {
        alert(`导出异常: ${err.message}`);
    } finally {
        zipBtn.innerHTML = '📦 ZIP 打包下载';
    }
}