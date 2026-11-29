# 随身 AI

手机负责摄像头、麦克风和扬声器，电脑负责语音识别、模型调用、工具执行和语音合成。手机浏览器直接打开，不需要安装 Android App。

## 能做什么

- 手机前置/后置摄像头预览，提问时只截图当前一帧。
- 点击麦克风说话，自动检测停顿后提交，回答结束后继续听。
- 聊天、看画面、专业问答三种模式。
- faster-whisper 本地中文识别；缺少模型时自动下载 `small`。
- 手机优先使用系统中文音色，电脑端可使用 Windows 音色。
- 通过 USB 或同一 Wi-Fi 连接手机。
- 服务端白名单 API 工具，API Key 不进入手机页面。

## 快速启动

要求 Windows 10/11、Python 3.11 或更高版本。首次使用：

1. 双击 `安装依赖.bat`（安装 faster-whisper，并自动下载用于手机连接的 adb）。
2. 双击 `启动.bat`。
3. 浏览器打开 `http://127.0.0.1:8766/`。
4. 点右上角设置，只填 API Key 即可。

接口地址和模型默认使用 opencode 兼容网关：

```text
接口地址：https://opencode.ai/inference/go/openai/v1
文字模型：glm-5.3-flash
视觉模型：glm-5.3-flash
```

如果使用其他 OpenAI 兼容服务，再展开“高级设置”修改地址和模型。

也可以手动启动：

```powershell
python -m pip install -r requirements.txt
python app.py
```

首次启动会把 faster-whisper `small` 模型下载到 `runtime/`，需要几分钟和约 460 MB 空间。之后启动不再重复下载。

## 连接手机

### USB 连接

1. 手机用能传数据的 USB 线连接电脑。
2. 打开手机开发者选项和 USB 调试。
3. 手机弹出“允许 USB 调试”时点允许。
4. 双击 `连接手机.bat`。

脚本会建立 `adb reverse tcp:8766 tcp:8766`，然后在手机打开 `http://127.0.0.1:8766/`。手机页面的摄像头和麦克风权限可以正常使用。

### 同一 Wi-Fi 连接

适用于 Android 11 及以上，不需要数据线：

1. 手机和电脑连接同一个 Wi-Fi。
2. 打开手机“设置 > 开发者选项 > 无线调试”。
3. 双击 `连接手机-WiFi.bat`。
4. 按提示输入手机配对弹窗中的 `IP:端口` 和六位配对码。

连接成功后仍然通过 `adb reverse` 访问 `http://127.0.0.1:8766/`，所以摄像头权限、隐私边界和 USB 模式一致。

> 不要直接用手机打开 `http://电脑局域网IP:8766/`。普通 HTTP 局域网地址在手机上通常不是安全上下文，浏览器会拒绝摄像头和麦克风。当前版本有意使用 `adb reverse` 解决这个问题。

### 延迟

局域网本身通常只增加几毫秒到几十毫秒延迟，远小于语音识别和模型响应时间。USB 和 Wi-Fi 的主要差别在连接稳定性，不在模型速度。

## 设置与隐私

- `config.local.json` 保存本机 API Key，已被 `.gitignore` 忽略，不会提交到 Git。
- 页面设置接口不会读回 API Key，也不会读回额外请求头的值。
- 摄像头默认优先选择物理摄像头，自动避开 EV、OBS 等虚拟摄像头。
- 摄像头只在提问时截取一帧，不持续上传视频。
- 音频临时文件在识别完成后删除；调试录音默认关闭。
- 会话历史和录音保存在本机 `data/`，不会进入仓库。

如果这个 Key 曾经被发到公开仓库、聊天记录或压缩包，请先到服务商后台作废并重新生成。

## 发布到 GitHub

本项目是“源码仓库 + 电脑本地运行”，不是 GitHub Pages 在线应用。它依赖本地 Python、语音模型、手机调试连接和本地摄像头，GitHub Pages 无法提供这些能力。

仓库只应提交源码、网页资源和文档。`.gitignore` 已排除：

```text
config.local.json
data/
runtime/
models/
bin/
platform-tools/
```

首次发布：

```powershell
git init
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/zhouyou521516/suishen-ai.git
git push -u origin main
```

不要把 `config.local.json`、录音、截图、本地模型或 `platform-tools` 强行加入 Git。

## 目录

```text
app.py                  本地 HTTP 服务、模型调用、语音识别
web/                    手机/电脑页面
tools/                  依赖安装与手机连接脚本
tests/                  单元测试
config.example.json     配置样例，不含密钥
```

## 测试

```powershell
python -m py_compile app.py
python -m unittest discover -s tests -v
node --check web/app.js
```

## 已知限制

- 手机页面需要保持前台，锁屏或切出浏览器后摄像头和麦克风可能被系统暂停。
- 当前是“分段识别 + 生成回答”，不是电话级全双工 WebRTC。
- 部分手机的省电策略会限制长时间通话，需要保持亮屏。
- 同一 Wi-Fi 模式依赖 Android 无线调试；路由器开启 AP 隔离时会连接失败。
