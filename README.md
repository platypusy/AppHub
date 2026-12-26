# AppHub

在一个窗口里查看 Windows 上安装的软件，并检查和下载 GitHub 软件的更新。当前版本 **v1.8.0**，更新内容见 [CHANGELOG](CHANGELOG.md)。

## 功能

- **软件清单**：汇总安装程序、商店应用、Steam / Epic 游戏和 npm 全局工具，可搜索、分类、隐藏和备注。也可以只显示 GitHub 软件。
- **版本识别**：综合安装记录、程序文件和软件自带的版本文件，并注明版本来源。
- **GitHub 更新**：按版本号比较，可选正式版或测试版，支持跳过指定版本，自动推荐适合 Windows 的文件；并支持检查 AppHub 自身更新。
- **下载校验**：只接受该仓库在 GitHub 上的发行文件；GitHub 提供 SHA-256 时核对，并显示数字签名状态。
- **不静默安装**：安装程序由你确认后打开；免安装版解压到新文件夹，旧文件夹保留。
- **后台批量更新与托盘进度**：确认待更新列表后一键转入后台顺序下载与校验（免安装版自动解压，安装程序下载就绪待确认）；关闭窗口时自动收起到系统托盘，右键托盘图标即可查看实时总进度与逐项状态。
- **网络**：系统代理、直接连接或自定义 HTTP / HTTPS / SOCKS5 代理（支持用户名密码验证）。
- **界面**：简体中文、繁體中文、English、日本語、Français、Русский；多套配色与深浅色主题。

## 下载使用

到 [Releases](../../releases/latest) 下载 `AppHub-v<版本号>-portable.zip`，解压后双击 `AppHub.exe`。

需要 Windows 10 / 11 64 位和 [WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)（Windows 11 自带）。程序没有数字签名，首次运行时 SmartScreen 可能提示。

## 追踪 GitHub 软件

程序不预置任何软件。点“添加软件”，填写安装路径和 GitHub 仓库，即可检查更新。

也可以在程序同目录新建 `catalog.local.json` 批量登记：`match` 是匹配安装名称的正则，免安装版改用 `path` 和 `exe`。

```json
{
  "apps": [
    {"id": "example", "name": "Example", "category": "其他", "repo": "owner/repo", "match": "^Example"}
  ]
}
```

## 隐私

没有遥测。程序会连接 GitHub 检查和下载更新，并调用 winget 与 npm 读取软件信息。清单和设置保存在程序同目录的 `apphub_data.json`；Token 和代理密码用 Windows DPAPI 加密。**分享程序文件夹前请删除 `apphub_data.json` 和 `catalog.local.json`。**

## 从源码运行

在 Python 3.12 上测试。

```bat
git clone https://github.com/platypusy/AppHub.git
cd AppHub
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

打包：

```bat
powershell -ExecutionPolicy Bypass -File build.ps1
```

## 贡献者

- [@platypusy](https://github.com/platypusy)
- **Antigravity (Gemini)** — v1.6.0–v1.8.0 协作开发（跳过版本、自身检查更新、SOCKS5 代理、后台批量更新、系统托盘进度、Fluent 2 界面与性能优化）
- **Claude** — v1.5.0 初始版本协作开发

## 许可证

[MIT](LICENSE)
