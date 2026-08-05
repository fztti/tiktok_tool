// =========================================================================
// Sakura Studio - 全局主题色切换引擎
// 通过 CSS 自定义属性实现运行时主题切换，支持 localStorage 持久化
// =========================================================================

/**
 * 预设主题色板
 * 每个主题定义一组 CSS 变量值，覆盖 :root 中的默认值
 */
const THEMES = {
    sakura: {
        name: '樱粉',
        label: '🌸 Sakura Pink',
        vars: {
            '--accent-pink': '#ff3366',
            '--accent-purple': '#8a2be2',
            '--accent-gradient': 'linear-gradient(135deg, #ff3366 0%, #8a2be2 100%)',
            '--glow-shadow': '0 0 25px rgba(255, 51, 102, 0.35)',
            '--glow-1': 'radial-gradient(circle, #ff3366 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #4a00e0 0%, transparent 70%)',
            '--badge-color': '#00ff88',
            '--progress-gradient': 'linear-gradient(90deg, #00ff88, #00bdff)',
        },
    },
    ocean: {
        name: '海洋',
        label: '🌊 Ocean Blue',
        vars: {
            '--accent-pink': '#2196F3',
            '--accent-purple': '#00BCD4',
            '--accent-gradient': 'linear-gradient(135deg, #2196F3 0%, #00BCD4 100%)',
            '--glow-shadow': '0 0 25px rgba(33, 150, 243, 0.35)',
            '--glow-1': 'radial-gradient(circle, #2196F3 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #00695C 0%, transparent 70%)',
            '--badge-color': '#4FC3F7',
            '--progress-gradient': 'linear-gradient(90deg, #4FC3F7, #00BCD4)',
        },
    },
    mint: {
        name: '薄荷',
        label: '🌿 Mint Green',
        vars: {
            '--accent-pink': '#4CAF50',
            '--accent-purple': '#8BC34A',
            '--accent-gradient': 'linear-gradient(135deg, #4CAF50 0%, #8BC34A 100%)',
            '--glow-shadow': '0 0 25px rgba(76, 175, 80, 0.35)',
            '--glow-1': 'radial-gradient(circle, #4CAF50 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #2E7D32 0%, transparent 70%)',
            '--badge-color': '#81C784',
            '--progress-gradient': 'linear-gradient(90deg, #81C784, #4CAF50)',
        },
    },
    sunset: {
        name: '日落',
        label: '🌅 Sunset Orange',
        vars: {
            '--accent-pink': '#FF5722',
            '--accent-purple': '#FF9800',
            '--accent-gradient': 'linear-gradient(135deg, #FF5722 0%, #FF9800 100%)',
            '--glow-shadow': '0 0 25px rgba(255, 87, 34, 0.35)',
            '--glow-1': 'radial-gradient(circle, #FF5722 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #E65100 0%, transparent 70%)',
            '--badge-color': '#FFB74D',
            '--progress-gradient': 'linear-gradient(90deg, #FFB74D, #FF5722)',
        },
    },
    lavender: {
        name: '薰衣草',
        label: '💜 Lavender Purple',
        vars: {
            '--accent-pink': '#9C27B0',
            '--accent-purple': '#E040FB',
            '--accent-gradient': 'linear-gradient(135deg, #9C27B0 0%, #E040FB 100%)',
            '--glow-shadow': '0 0 25px rgba(156, 39, 176, 0.35)',
            '--glow-1': 'radial-gradient(circle, #9C27B0 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #4A148C 0%, transparent 70%)',
            '--badge-color': '#CE93D8',
            '--progress-gradient': 'linear-gradient(90deg, #CE93D8, #9C27B0)',
        },
    },
    cyberpunk: {
        name: '赛博',
        label: '💠 Cyberpunk',
        vars: {
            '--accent-pink': '#00E5FF',
            '--accent-purple': '#FF00FF',
            '--accent-gradient': 'linear-gradient(135deg, #00E5FF 0%, #FF00FF 100%)',
            '--glow-shadow': '0 0 25px rgba(0, 229, 255, 0.35)',
            '--glow-1': 'radial-gradient(circle, #00E5FF 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #FF00FF 0%, transparent 70%)',
            '--badge-color': '#00E5FF',
            '--progress-gradient': 'linear-gradient(90deg, #00E5FF, #FF00FF)',
        },
    },
    midnight: {
        name: '暗夜',
        label: '🌙 Midnight',
        vars: {
            '--accent-pink': '#B0BEC5',
            '--accent-purple': '#78909C',
            '--accent-gradient': 'linear-gradient(135deg, #B0BEC5 0%, #78909C 100%)',
            '--glow-shadow': '0 0 25px rgba(176, 190, 197, 0.2)',
            '--glow-1': 'radial-gradient(circle, #455A64 0%, transparent 70%)',
            '--glow-2': 'radial-gradient(circle, #263238 0%, transparent 70%)',
            '--badge-color': '#78909C',
            '--progress-gradient': 'linear-gradient(90deg, #78909C, #455A64)',
            // 暗夜主题额外调整背景更暗
            '--bg-primary': '#050608',
            '--card-bg': 'rgba(18, 20, 26, 0.85)',
        },
    },
};

// 当前主题名称
let currentTheme = localStorage.getItem('sakura-theme') || 'sakura';

/**
 * 应用主题：遍历替换所有 CSS 变量
 */
function applyTheme(themeName) {
    const theme = THEMES[themeName];
    if (!theme) return;

    const root = document.documentElement;
    for (const [key, value] of Object.entries(theme.vars)) {
        root.style.setProperty(key, value);
    }

    currentTheme = themeName;
    localStorage.setItem('sakura-theme', themeName);

    // 更新主题选择器按钮的高亮状态
    document.querySelectorAll('.theme-dot').forEach(el => {
        const t = el.dataset.theme;
        el.classList.toggle('active', t === themeName);
    });

    // 更新导航栏主题按钮的提示文本
    const themeBtn = document.getElementById('themeToggleBtn');
    if (themeBtn) {
        themeBtn.title = `主题色: ${theme.label}`;
    }
}

// =========================================================================
// 模式系统 — 白天 / 夜间 / 跟随系统
// =========================================================================

const MODES = {
    dark: {
        name: '夜间',
        label: '🌙 夜间模式',
        vars: {
            '--bg-primary': '#0b0c10',
            '--bg-secondary': '#1f2833',
            '--card-bg': 'rgba(26, 29, 36, 0.75)',
            '--card-border': 'rgba(255, 255, 255, 0.08)',
            '--text-primary': '#ffffff',
            '--text-secondary': '#a0a6b2',
            '--border-subtle': 'rgba(255, 255, 255, 0.08)',
            '--bg-element': 'rgba(0, 0, 0, 0.3)',
            '--bg-hover': 'rgba(255, 255, 255, 0.05)',
            '--scrollbar-track': 'rgba(0, 0, 0, 0.2)',
            '--scrollbar-thumb': 'rgba(255, 255, 255, 0.2)',
            '--switch-off-bg': 'rgba(255, 255, 255, 0.15)',
            '--spinner-track': 'rgba(255, 255, 255, 0.2)',
        },
    },
    light: {
        name: '白天',
        label: '☀️ 白天模式',
        vars: {
            '--bg-primary': '#f5f7fa',
            '--bg-secondary': '#ffffff',
            '--card-bg': 'rgba(255, 255, 255, 0.85)',
            '--card-border': 'rgba(0, 0, 0, 0.08)',
            '--text-primary': '#1a1a1a',
            '--text-secondary': '#666666',
            '--border-subtle': 'rgba(0, 0, 0, 0.08)',
            '--bg-element': 'rgba(0, 0, 0, 0.06)',
            '--bg-hover': 'rgba(0, 0, 0, 0.06)',
            '--scrollbar-track': 'rgba(0, 0, 0, 0.08)',
            '--scrollbar-thumb': 'rgba(0, 0, 0, 0.15)',
            '--switch-off-bg': 'rgba(0, 0, 0, 0.15)',
            '--spinner-track': 'rgba(0, 0, 0, 0.15)',
        },
    },
};

// 当前模式名称
let currentMode = localStorage.getItem('sakura-mode') || 'dark';

/**
 * 应用模式：将模式对应的 CSS 变量写入 :root
 */
function applyMode(modeName) {
    if (modeName === 'system') {
        applySystemMode();
        currentMode = 'system';
        localStorage.setItem('sakura-mode', 'system');
        updateModeDots();
        return;
    }

    const mode = MODES[modeName];
    if (!mode) return;

    const root = document.documentElement;
    for (const [key, value] of Object.entries(mode.vars)) {
        root.style.setProperty(key, value);
    }

    currentMode = modeName;
    localStorage.setItem('sakura-mode', modeName);
    updateModeDots();
}

/**
 * 跟随系统：根据 prefers-color-scheme 自动选择 dark/light
 */
function applySystemMode() {
    const isDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    const mode = isDark ? MODES.dark : MODES.light;
    const root = document.documentElement;
    for (const [key, value] of Object.entries(mode.vars)) {
        root.style.setProperty(key, value);
    }
}

/**
 * 监听系统主题变化（仅当模式为 system 时生效）
 */
function setupSystemModeListener() {
    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)');
    const handler = () => {
        if (currentMode === 'system') {
            applySystemMode();
        }
    };
    // 现代浏览器支持 addEventListener，旧版 Safari 用 addListener
    if (mediaQuery.addEventListener) {
        mediaQuery.addEventListener('change', handler);
    } else {
        mediaQuery.addListener(handler);
    }
}

/**
 * 更新模式选择器的激活状态
 */
function updateModeDots() {
    document.querySelectorAll('.mode-dot').forEach(el => {
        const m = el.dataset.mode;
        el.classList.toggle('active', m === currentMode);
    });
}

/**
 * 切换主题下拉面板的显示/隐藏
 */
function toggleThemePanel() {
    const panel = document.getElementById('themePanel');
    if (!panel) return;
    const isHidden = panel.classList.contains('hidden');
    panel.classList.toggle('hidden', !isHidden);
}

/**
 * 点击页面其他区域时关闭主题面板
 */
document.addEventListener('click', (e) => {
    const panel = document.getElementById('themePanel');
    const btn = document.getElementById('themeToggleBtn');
    if (panel && !panel.classList.contains('hidden')) {
        if (!panel.contains(e.target) && !btn.contains(e.target)) {
            panel.classList.add('hidden');
        }
    }
});

// DOM 加载完成后渲染主题选择器 UI 并初始化模式
document.addEventListener('DOMContentLoaded', () => {
    renderThemeUI();
    applyTheme(currentTheme);
    applyMode(currentMode);
    setupSystemModeListener();
});

/**
 * 渲染主题选择器 UI（在导航栏右侧）
 * 创建一个 navbar-right 容器，包含主题切换按钮、面板和 badge-status
 * 适配所有页面的 navbar space-between 布局
 */
function renderThemeUI() {
    const navbar = document.querySelector('.navbar');
    if (!navbar) return;

    // 如果已经渲染过了，跳过
    if (document.getElementById('themeToggleBtn')) return;

    const badge = document.querySelector('.badge-status');
    if (!badge) return;

    // 创建右侧容器
    const right = document.createElement('div');
    right.className = 'navbar-right';

    // 创建主题切换按钮
    const btn = document.createElement('button');
    btn.id = 'themeToggleBtn';
    btn.className = 'theme-toggle-btn';
    btn.title = '切换主题色';
    btn.innerHTML = '<span class="theme-icon">🎨</span>';
    btn.onclick = toggleThemePanel;

    // 创建主题面板
    const panel = document.createElement('div');
    panel.id = 'themePanel';
    panel.className = 'theme-panel hidden';

    // 面板标题
    const title = document.createElement('div');
    title.className = 'theme-panel-title';
    title.textContent = '选择主题色';
    panel.appendChild(title);

    // 主题色块网格
    const grid = document.createElement('div');
    grid.className = 'theme-grid';

    for (const [key, theme] of Object.entries(THEMES)) {
        const dot = document.createElement('button');
        dot.className = 'theme-dot' + (key === currentTheme ? ' active' : '');
        dot.dataset.theme = key;
        dot.title = theme.label;

        // 取渐变色的第一种颜色作为色块预览
        const color1 = theme.vars['--accent-pink'];
        const color2 = theme.vars['--accent-purple'];
        dot.style.background = `linear-gradient(135deg, ${color1}, ${color2})`;

        // 名称标签
        const nameSpan = document.createElement('span');
        nameSpan.className = 'theme-dot-name';
        nameSpan.textContent = theme.name;
        dot.appendChild(nameSpan);

        dot.onclick = () => applyTheme(key);
        grid.appendChild(dot);
    }

    panel.appendChild(grid);

    // ── 模式选择器 ──
    const modeSection = document.createElement('div');
    modeSection.className = 'mode-section';

    const modeTitle = document.createElement('div');
    modeTitle.className = 'mode-panel-title';
    modeTitle.textContent = '显示模式';
    modeSection.appendChild(modeTitle);

    const modeGrid = document.createElement('div');
    modeGrid.className = 'mode-grid';

    for (const [key, mode] of Object.entries(MODES)) {
        const dot = document.createElement('button');
        dot.className = 'mode-dot' + (key === currentMode ? ' active' : '');
        dot.dataset.mode = key;
        dot.title = mode.label;

        // 用预览色块区分模式
        if (key === 'dark') {
            dot.style.setProperty('--dot-color', '#0b0c10');
        } else {
            dot.style.setProperty('--dot-color', '#f5f7fa');
        }

        const nameSpan = document.createElement('span');
        nameSpan.className = 'mode-dot-name';
        nameSpan.textContent = mode.name;
        dot.appendChild(nameSpan);

        dot.onclick = () => applyMode(key);
        modeGrid.appendChild(dot);
    }

    // 追加"跟随系统"按钮（不在 MODES 内，因为它的值是动态的）
    const sysDot = document.createElement('button');
    sysDot.className = 'mode-dot system' + (currentMode === 'system' ? ' active' : '');
    sysDot.dataset.mode = 'system';
    sysDot.title = '跟随系统';
    const sysName = document.createElement('span');
    sysName.className = 'mode-dot-name';
    sysName.textContent = '跟随系统';
    sysDot.appendChild(sysName);
    sysDot.onclick = () => applyMode('system');
    modeGrid.appendChild(sysDot);

    modeSection.appendChild(modeGrid);
    panel.appendChild(modeSection);

    // 将 badge-status 从当前位置移除
    badge.parentNode.removeChild(badge);

    // 组装 navbar-right：按钮 → 面板 → badge-status
    right.appendChild(btn);
    right.appendChild(panel);
    right.appendChild(badge);

    // 追加到 navbar 末尾
    navbar.appendChild(right);
}