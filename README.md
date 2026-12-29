<p align="center"><img src="assets/mark.png" width="88" alt="Grass"></p>
<h1 align="center">Grass</h1>
<p align="center">Windows 桌面助手 · 1.0.1 · x64</p>
<p align="center"><img src="assets/glow-right.png" width="458" alt="Grass 悬浮对话框"></p>

用一句话告诉 Grass 你想做什么。它能查找应用、查看选定显示器的画面，并在授权后操作键盘和鼠标。执行时可以补充要求，也可以按 **Esc** 停止。

[下载 Windows 版](https://github.com/nianmo539-cloud/Grass/releases/latest) · [提建议](https://github.com/nianmo539-cloud/Grass/issues/new) · [中文宣传片](assets/Grass-1.0.mp4) · [光环动效](assets/halo.mp4) · [设置预览](assets/layout.png) · [使用说明](使用说明.txt)

## 欢迎大家提建议！

你最想让 Grass 帮你完成什么任务？哪一步用起来还不顺手？欢迎在 [GitHub Issues](https://github.com/nianmo539-cloud/Grass/issues) 分享想法、提出功能需求，或给已有的建议点个 👍。

如果遇到问题，请告诉我们你说了什么、希望 Grass 怎么做，以及它实际做了什么。反馈会公开显示，请先隐去密钥、账号和截图中的私人信息。

## 第一次使用

1. 将 `Grass-1.0.1-win-x64.zip` 完整解压到一个短路径，运行里面的 `Grass.exe`。请勿单独移动程序文件。
2. 打开 **… → 设置**，选择本机或云端视觉模型。使用本机视觉时，先安装或启动模型服务，再点「验图」。仅离线朗读不需要密钥。
3. 选择显示器与麦克风，保留「请求批准」，保存后试试「打开画图」。点击麦克风可改用语音输入。

## 能做什么

- **找应用**：查询 Windows 应用目录、程序注册信息及快捷方式，必要时切换到开始菜单搜索。
- **看屏操作**：结合模型、Windows 控件和文字识别定位目标，支持任务中途修改。
- **语音交互**：本地语音识别、六种离线音色、耳机打断模式。
- **文档与设计**：新建 Word、PowerPoint 和 Excel 文件，或调用已安装的 Photoshop、After Effects 创建图层与合成。

## 隐私与控制

使用云模型时，任务内容和所选显示器的画面可能发给服务商，实时语音接口还可能接收音频。开始前请隐藏敏感窗口。完全访问允许模型直接执行操作，停止不会撤销已经完成的动作。建议先使用请求批准。

## 开发

[构建与测试说明](开发说明.txt) · [更新记录](CHANGELOG.md) · [第三方声明](NOTICE.txt)

仓库不包含 Python 运行环境、语音模型或用户配置。构建需使用配套免安装包中的运行环境和模型。宣传片为功能示意，不是实机执行记录。
