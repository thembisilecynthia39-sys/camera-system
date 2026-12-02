# Wi-Fi 与有线 HTTP 双通道：每个任务手动选线

更新日期：2026-11-10（Asia/Shanghai）。项目：`/home/jetson/3DGS/camera_system`。

最终需求是两张网卡同时在线，每个任务手动选择 Wi-Fi 或网线。照片只从所选通道发送；选定通道失败时保留任务，不自动换线。设置页已取消优先级和自动回退选项。旧配置中的 `fallback_enabled` 仅兼容读取，不再触发回退。

## 1. 当前实际状态

| 项目 | 已检查结果 |
| --- | --- |
| Jetson 有线 | `eth0`，别名 `enP8p1s0`，1000 Mbps 全双工，已配置 `192.168.77.1/24` |
| Jetson Wi-Fi | `wlan0`，`192.168.31.176/24`，持续在线 |
| 默认路由 | `via 192.168.31.1 dev wlan0`，metric 600；有线配置前后未改变 |
| 到有线 RX 的路由 | `192.168.77.2 dev eth0 src 192.168.77.1` |
| 网络管理 | NetworkManager 1.22.10 |
| 专用有线配置 | `camera-system-rx-lan`，UUID `5bc0f724-2423-4062-968f-79015f140cab`；无网关和 DNS，never-default；原“有线连接 1”保留 |
| 当前 Wi-Fi RX | `http://192.168.31.53:8000`，实测 `GET /health` 为 HTTP 200、`status=ok` |
| 有线 RX | `http://192.168.77.2:8000`，实测 `/health` 和 `/upload` 均返回 HTTP 200 |
| Windows 有线入口 | 初次提供的是 `169.254.44.100/16`；当前 `192.168.77.2:8000` 已通过 TCP、HTTP 与照片实传验证 |
| Windows/WSL Wi-Fi | `192.168.31.53/24`；WSL 对应 `eth5`，RX 显示运行在 8000 端口 |

专用 `192.168.77.0/24` 与 Jetson 已检查的全部路由、Windows 已展示的网卡网段不重叠。Windows 其他已展示地址包括 VMware `192.168.60.1/24`、Meta `198.18.0.1/30`、Tailscale `100.65.114.51/32`。

已在 Jetson 创建专用有线连接；2026-11-10 向真实 RX 完成了一次八照片上传。没有修改 Windows、WSL 或 RX 服务源码。**有线照片实传已验证；完全关闭 Wi-Fi/外网的场景尚未实测。**

## 2. 桌面启动与每任务选择

重启应用以加载新增控件：

```bash
/home/jetson/3DGS/camera_system/scripts/jetson/run.sh
```

该脚本使用项目 `.venv-jetson` 和用户配置 `/home/jetson/.config/camera-system/settings.yaml`。

1. 在“设置 → 服务连接”分别保存 Wi-Fi RX 和有线 RX 地址。
2. 采集或导入八张照片，在“传输与重建 → 本任务传输线路”选择 **Wi-Fi（HTTP）** 或 **网线（HTTP）**。
3. 确认页面显示的目标服务地址，点击“上传并重建”。上传、启动重建、状态查询、结果与评估下载、ACK 均使用所选线路。
4. 选线随任务持久保存；恢复任务时沿用其选择。传输进行中不能更改线路。
5. 失败后可手动改选线路再重试；成功回执和原任务 ID 会复用，不会因为换线路重新上传照片。接收结果不确定时仍需先核对 RX，详见第 5 节。

老任务没有 `transport` 字段时默认 Wi-Fi。应用保持原有逐任务执行方式。

当前桌面配置：

```yaml
wsl_service_url: http://192.168.31.53:8000
wired_service_url: http://192.168.77.2:8000
health_path: /health
upload_path: /upload
upload_deduplication_confirmed: false
```

原地址 `http://10.150.14.62:8000` 最近连接超时；旧配置保存在：

- `runtime/network-backup/20261109/settings-before-manual.yaml`
- `runtime/network-backup/20261109/tx-rx-before-manual.yaml`

## 3. CLI 选线

`Tx_Rx/config.yaml` 保存两条地址和 CLI 默认线路：

```yaml
server_url: http://192.168.31.53:8000
wired_server_url: http://192.168.77.2:8000
transport: wifi
health_path: /health
upload_path: /upload
upload_deduplication_confirmed: false
```

每次任务用 `--transport` 覆盖默认值：

```bash
cd /home/jetson/3DGS/camera_system
PYTHONPATH=Tx_Rx .venv-jetson/bin/python -m tx_rx.jetson_client.transfer \
  --capture-dir /absolute/path/to/capture \
  --config /home/jetson/3DGS/camera_system/Tx_Rx/config.yaml \
  --transport wired
```

改成 `--transport wifi` 即使用 Wi-Fi；不传该参数则采用配置文件的 `transport`。Python API 的 `upload_staged_task(..., transport="wifi"|"wired")` 同样按任务选线。原来的调用方式继续可用，默认走 Wi-Fi。

## 4. Windows 有线地址配置参考

两端现已通过 `192.168.77.1 → 192.168.77.2:8000` 完成实际上传，Wi-Fi 与 SSH 保持在线。下面命令仅作重新部署参考；已经配置的电脑不必重复添加地址。专用以太网不指定默认网关，不设置 DNS。

在**管理员 Windows PowerShell**执行，不能在 WSL shell 中直接执行：

```powershell
New-NetIPAddress -InterfaceAlias "以太网" -AddressFamily IPv4 -IPAddress 192.168.77.2 -PrefixLength 24
Get-NetIPAddress -InterfaceAlias "以太网" -AddressFamily IPv4
```

添加静态地址会自动关闭该适配器 DHCP，不修改 WLAN 或 VPN 网卡；命令不传 `DefaultGateway`。若该地址已经存在，只执行查询命令。依据 [Microsoft New-NetIPAddress 文档](https://learn.microsoft.com/en-us/powershell/module/nettcpip/new-netipaddress?view=windowsserver2025-ps)。

地址生效后，由 Jetson 测试 `http://192.168.77.2:8000/health`。WSL 已展示与 Windows 相同的有线接口地址，先验证现有服务的 LAN 可达性。若失败，再核对 RX 监听地址和 Windows/Hyper-V 防火墙；是否需要端口转发取决于实际 WSL 网络模式，本次未新增转发或更改网络模式。相关行为见 [Microsoft WSL 网络文档](https://learn.microsoft.com/en-us/windows/wsl/networking)。

Jetson 网络配置部署记录（本机已经执行，不要重复创建同名连接）：

```bash
sudo nmcli connection add type ethernet ifname eth0 con-name camera-system-rx-lan \
  ipv4.method manual ipv4.addresses 192.168.77.1/24 \
  ipv4.gateway "" ipv4.dns "" \
  ipv4.never-default yes ipv4.ignore-auto-routes yes ipv4.ignore-auto-dns yes \
  ipv6.method disabled ipv6.never-default yes \
  connection.autoconnect yes connection.autoconnect-priority 50
sudo nmcli connection up camera-system-rx-lan ifname eth0
```

可用 `ip route show default` 确认默认路由仍为 Wi-Fi；`ip route get 192.168.77.2` 应显示 `eth0`。撤销专用配置时仅删除 `camera-system-rx-lan`，原 Wi-Fi 和原有线配置仍保留。

## 5. HTTP 协议、超时和失败重试

两条入口必须对应同一 RX 任务库和文件目录，接口及照片格式保持兼容：

```text
POST <所选RX地址><upload_path>        # 默认 /upload
Content-Type: multipart/form-data
file:     <capture_id>.zip，application/zip
checksum: 64 位十六进制任务文件集合 SHA-256
```

ZIP 为 `task.json`、`metadata.json`、`images/0.jpg` 到 `images/7.jpg`，照片不转码。checksum 沿用 `_task_checksum` 算法：按文件 relative_path 排序，将 `relative_path + NUL + size_bytes + NUL + sha256 + LF` 的 UTF-8 字节依次送入 SHA-256；它不是 ZIP 字节哈希。TX 没有配置 Authorization、Basic Auth、Token 或认证 Cookie；HTTP Session 禁用环境代理和 netrc。

RX 成功响应沿用：

```json
{
  "message_type": "upload_received",
  "task_id": "task-<RX任务标识>",
  "capture_id": "<原capture_id>",
  "status": "ready",
  "duplicate": false
}
```

TX 校验 HTTP、JSON、capture_id、task_id 和状态后才认定成功并保存 `upload.json`。重复上传若由 RX 去重，应返回原 task_id、`duplicate=true` 和原任务状态。

- 只访问所选通道；另一通道健康也不会被自动使用。
- 单次连接最多 2 秒；探测单次读取最多 2 秒。上传配置 300 秒；普通请求桌面 30 秒、CLI 当前 300 秒。这些请求超时不等于整个上传的总耗时上限。
- 状态轮询间隔 2 秒，重建总预算 21600 秒，下载总预算 600 秒。现有读取超时观察循环和用户重试均留在所选通道；任务失败后由用户决定是否换线。
- `health_path` 配置 RX 实际提供、返回 HTTP 200 和 `status=ok` 的只读接口；没有此接口设为 `""`，以真实上传验证服务。不会仅根据插线或 TCP 连通判断成功。
- 上传前原子保存 `upload-pending.json`。明确未建立连接的失败允许重试；断流、等待应答超时、无效响应或接收后服务报错均可能已落盘，默认保留 pending，阻止盲目重发和换线重发。
- 仅在 RX 确认持久、并发安全的 checksum 去重，且双入口共享状态后，才启用 `upload_deduplication_confirmed=true`；此时用户可以手动重试或换线重试。启用该开关也不会自动换线或双路发送。
- RX 未确认去重时，用 pending 的 capture_id/checksum 核对是否收到；只有确认未收到后才删除 pending 重试。已收到则取回原回执或由 RX 提供已确认的去重能力，不凭本地超时认定失败。
- 成功回执会复用。旧 Wi-Fi 地址变化时，先通过已知 task_id 查询并核对身份；查询失败保留回执和照片，不重建或重新上传原任务。

照片和暂存目录在失败、取消后保留；仅清理可重新生成的临时 ZIP。`upload.json.transport_url` 记录实际成功发送的入口，任务状态的 `transport` 保存用户选线。

上传后的原接口仍为 `POST /reconstruct`，JSON `{"task_id":"..."}`，带 `Idempotency-Key: <task_id>`；状态使用 `GET /status/<task_id>`。结果 metadata、Range 下载、SHA-256 校验、结果 ACK 和可选评估接口保持原协议。已发启动请求的任务重试时先查询状态，避免盲目再次启动。

## 6. RX 对接清单与现场验收

RX 端需要：

1. 配好 Windows 专用有线地址，确认 WSL RX 接受该网线上的 TCP 8000，按实际网络模式核对防火墙及发布方式。
2. 两入口共享任务库和文件目录，确认现有 multipart `/upload` 格式、探测接口及认证要求。
3. 若需支持不确定交付后的重试，按 checksum/capture_id 持久、原子去重，重复请求返回原 task_id；同时确认启动重建与 ACK 的幂等语义。
4. 未实现去重时提供人工核对和取回回执的方法；本次未假定存在哈希查询或去重查询接口。

现场验证状态（2026-11-10）：

- Wi-Fi 的 TCP、`/health` 和查询本次相同 task_id 已验证；此次没有另发一份 Wi-Fi 照片包。
- 选择网线向 `192.168.77.2:8000` 上传八张照片已通过；实际连接源 IP 为 `192.168.77.1`，响应 HTTP 200。完全断外网未实测。
- 所选通道不可用时，确认失败保留照片、不会偷偷改走另一通道；恢复该通道后可重试。
- 手动换线重试已成功上传的任务，确认复用同一远端任务；已收到但响应丢失的情况按上节去重规则验证。

本地测试使用回环 HTTP 模拟接收端，覆盖两种选线、普通及流式 multipart、失败不自动换线、恢复后重试、用户手动换线、未知交付保护、回执与 task_id 复用、设置保存及旧地址变化后的身份核对。有线照片实传已验证；拔线、恢复、完全断开 Wi-Fi/外网及真实 RX 去重仍需分别进行现场验证，不能用本次成功上传代替这些场景。


## 7. 本次验证命令与结果

正式项目环境 **190 passed（28.61 秒）**：

```bash
cd /home/jetson/3DGS/camera_system
PYTHONDONTWRITEBYTECODE=1 QT_QPA_PLATFORM=offscreen .venv-jetson/bin/python -m pytest \
  Tx_Rx/tests \
  tests/app_shell/test_wired_transport.py \
  tests/app_shell/test_reconstruction_workflow.py \
  tests/app_shell/test_settings_network.py \
  tests/app_shell/test_service_address_update.py \
  tests/app_shell/test_app_shell.py \
  tests/app_shell/test_stability_features.py \
  tests/app_shell/test_ui_design_system.py \
  -q -p no:cacheprovider
```


## 8. 2026-11-10 有线照片实传记录

- 使用现有八张真实照片新建独立测试任务 `wired-test-20261110-100115-454754`；原照片、原任务与旧回执保持不变。
- 照片总大小 708869 字节，发送的 ZIP/multipart 631417 字节。上传流程耗时约 0.33 秒，包含打包、连接、接收端应答及本地回执保存；不代表大文件持续吞吐性能。
- 实际 POST：`192.168.77.1 → http://192.168.77.2:8000/upload`，HTTP 200，返回 `upload_received`、`status=ready`、`duplicate=false`。本地 pending 已清除，照片全部保留。
- RX task_id：`task-420d6df68b17dd4697456c68ad22fa599cf204847059da319b783b96379a7424`。
- TX 没有调用 `/reconstruct`。RX 在上传后自行进入 `running_colmap`，随后报告 `running_3dgs`、进度 55%。本地已记录 RX 已启动，后续继续原任务时不重复上传或盲目发启动请求。
- Wi-Fi 与有线入口均能查询到该 task_id/capture_id，确认两条入口对应同一任务。此项不等同于验证了不确定交付后的去重。
- 原始回执：`runtime/staging/wired-test-20261110-100115-454754/upload.json`。
- 测试记录：`runtime/staging/wired-test-20261110-100115-454754/wired-upload-test.json`。

RX 地址可在设置页修改；专用有线 IP 是静态网络配置，可按新网段在两端同步调整。固定私有地址、直接 HTTP、禁用环境代理的照片上传不依赖外网或 Wi-Fi，但要求两端网线链路、同网段地址、RX 服务及防火墙允许访问。本次保持 Wi-Fi 在线，仅确认上传实际走了有线。
