import os
import shutil
import subprocess
import sys

def build_standalone():
    print("=========================================================================")
    print(" 🌸 Sakura Studio - Windows Portable Standalone Bundler")
    print(" Port: 38000")
    print("=========================================================================")
    
    base_dir = os.path.dirname(os.path.abspath(__file__))
    dist_dir = os.path.join(base_dir, "dist", "SakuraStudio_绿色免安装版")
    
    # 1. 确保安装了 pyinstaller
    try:
        import PyInstaller
    except ImportError:
        print("Status: Installing PyInstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller", "-i", "https://pypi.tuna.tsinghua.edu.cn/simple"])
        
    # 2. 执行 PyInstaller 打包命令
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--add-data", f"static{os.pathsep}static",
        "--add-data", f"backend{os.pathsep}backend",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols",
        "--hidden-import", "uvicorn.protocols.http",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "mediapipe",
        "--hidden-import", "imageio_ffmpeg",
        "--hidden-import", "yt_dlp",
        "--name", "SakuraStudio_Engine",
        "app.py"
    ]
    
    print("Status: Building standalone application, please wait 2-3 minutes...")
    subprocess.check_call(cmd)
    
    # 3. 移动整理到目标文件夹
    build_out = os.path.join(base_dir, "dist", "SakuraStudio_Engine")
    if os.path.exists(dist_dir):
        shutil.rmtree(dist_dir)
    shutil.move(build_out, dist_dir)
    
    # 4. 在免安装版文件夹中生成极简的双击启动批处理
    launcher_bat = os.path.join(dist_dir, "双击启动换色平台(免安装版).bat")
    with open(launcher_bat, "w", encoding="utf-8") as f:
        f.write('@echo off\n')
        f.write('cd /d "%~dp0"\n')
        f.write('chcp 65001 >nul\n')
        f.write('title Sakura Studio - AI Color Changer\n')
        f.write('echo =======================================================\n')
        f.write('echo Sakura Studio - Standalone Edition v2.0\n')
        f.write('echo Port: 38000\n')
        f.write('echo =======================================================\n')
        f.write('echo Status: Launching browser at http://127.0.0.1:38000\n')
        f.write('start "" http://127.0.0.1:38000\n')
        f.write('SakuraStudio_Engine.exe\n')
        f.write('pause\n')
        
    print("=========================================================================")
    print(" 🎉 Standalone package created successfully!")
    print(f" Output directory: {dist_dir}")
    print(" You can now compress this directory and share it with your friend!")
    print("=========================================================================")

if __name__ == "__main__":
    build_standalone()
