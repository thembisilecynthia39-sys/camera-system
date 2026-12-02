# TX 设置页运行状态与服务地址更新计划

> 在当前会话内逐项实现并验证；用户已授权修改地址、添加 TX 设置状态，以及提供 RX 端提示词。

**Goal:** 更新当前 RX 地址，在设置页显示 TX 客户端运行状态和动态 Jetson IPv4，并交付 WSL 启动提示词。

**Architecture:** 使用 QtNetwork 枚举活动网卡，不连接外部服务。在设置页打开时、显示期间每 5 秒及手动刷新时更新只读信息，隐藏时停止定时刷新。沿用 Qt Widgets 界面及 Jetson 的 PyQt5 兼容层。

**Tech Stack:** Python 3.8+、PySide6 API / PyQt5、pytest、现有 YAML 配置。

## 约束

- TX 是 HTTP 客户端，“已开启”表示当前应用运行；不代表 RX 连通、正在采集或正在上传。
- 枚举活动非回环接口，显示网卡名和 IPv4；过滤 IPv6、回环、链路本地、未指定及组播地址。
- 不硬编码 Jetson IP，不发起 DNS、HTTP 或其他外部探测；地址可选中复制。
- 断网及读取失败时显示原因，保持 TX 客户端运行状态和可编辑设置。
- 保留用户未提交的现有改动，只修改目标配置行和本功能涉及的文件。

## Task 1: 动态地址与设置页

**Files:**
- Create: `src/camera_system_app/infrastructure/network.py`
- Create: `multiwebcam/src/PySide6/QtNetwork.py`
- Modify: `src/camera_system_app/ui/pages/settings.py`
- Test: `tests/app_shell/test_settings_network.py`

**Interfaces:** `local_ipv4_addresses() -> List[Tuple[str, str]]` 返回去重的 `(网卡名, IPv4)`；设置页负责展示、错误提示及刷新生命周期。

- [ ] 先添加失败测试：真实 Qt 设置页展示运行状态；点击刷新后替换旧地址，保留用户尚未保存的 RX 输入；离线或枚举失败仍可使用页面。
- [ ] 添加网卡边界测试：活动与禁用接口、回环、IPv6、多 IPv4 和重复地址。
- [ ] 执行失败测试，确认失败来自当前没有状态区和地址枚举功能。
- [ ] 添加 QtNetwork 兼容模块及地址读取函数，设置页新增只读状态区、刷新按钮和仅可见时活动的 5 秒定时器。
- [ ] 运行新增测试及现有设置/界面回归检查，检查显示/隐藏时的刷新和定时器退出。

## Task 2: 地址与交付

**Files:**
- Modify: `/home/jetson/.config/camera-system/settings.yaml`
- Modify: `Tx_Rx/config.yaml`
- Create: `/home/jetson/Desktop/RX端_WSL启动状态与地址提示词.md`

- [ ] 只将两份配置中的 `http://10.150.14.62:8000` 更新为 `http://192.168.31.50:8000`。
- [ ] 写明 RX 启动提示的健康检查、动态选址、代理绕过、超时及交互 shell 接入验收要求。
- [ ] 完成临时目录内实现和检查后，将已验证的文件写回目标位置；写回前校验原文件未被其他进程修改。
- [ ] 验证实际配置加载与本机网卡枚举，交付提示词路径，并说明重启应用后生效。
