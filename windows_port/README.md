# Windows 11 Qt 外壳

这个目录提供第一阶段的 Windows 11 启动入口：安装桌面 Python 依赖，启动
`camera_system_app` 的 Qt 主窗口，并显式关闭摄像头、CUDA、GStreamer、TensorRT
和重建服务初始化。

## 环境要求

- Windows 11 x64
- Python 3.11 x64，并且 PowerShell 可以找到 `py` 启动器
- 允许当前 PowerShell 会话执行脚本

## 安装与启动

在仓库根目录打开 PowerShell，依次执行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\windows_port\install.ps1
.\windows_port\smoke_test.ps1
.\windows_port\run.ps1
```

`smoke_test.ps1` 会自动启动并关闭 Qt 窗口，用于确认 Python、PySide6 和应用
外壳可以正常组合。通过后再执行 `run.ps1` 打开主窗口。

q3dviewer 在启动脚本中直接从源码目录加载，不会在这个阶段触发可选 CUDA
扩展编译。

本阶段的目标是先让主窗口在 Windows 11 上运行起来；摄像头采集、Jetson
GStreamer/CUDA、TensorRT 和完整重建链路仍保持关闭，后续再单独适配。
