# PineaCAM WebRTC 视频入口

此目录提供 Hackflows CAM 第一阶段的 MaixPy 视频入口。程序把相机交给设备端 WebRTC 服务，工作台的本地播放器直接呈现设备 H264 帧，并在帧时间推进后标记为实时画面。

## 板端应用

- `main.py`：640×480 YVU420SP 相机及 WebRTC 生命周期。
- `app.yaml`：已按设备现有应用清单字段编写，应用入口由 `main.py` 自动识别。
- `icon.png`：应用图标。

将此目录内容复制到新目录 `/maixapp/apps/pineacam-webrtc/`，确认目标目录尚不存在，避免覆盖已有应用。然后刷新应用列表：

```sh
python3 /maixapp/apps/gen_app_info.py
```

在复制前先确认目录已有内容并备份；不要覆盖设备上同名的用户数据。首次可通过设备现有 MaixPy 控制台运行 `main.py` 验证 API。程序启动后查找 `CAM_URL=` 行，把其 URL 复制到 Hackflows 工作台的“松果 CAM”卡片。

## 相机占用与停止

相机是独占资源。开始前停止 SongBan/O5 Harness 或其他正在使用相机的应用，只运行一个相机所有者。脚本在 `/maixapp/modelbest/run/busy` 中记录自身 PID；发现本程序的 PID 已退出时会回收自己的旧标记，发现本程序仍在运行或标记属于其他应用时会拒绝启动。正常停止或异常退出时仅清除内容仍属于本进程的标记。若设备强制终止进程，下一次启动会先验证旧 PID 已退出再清理旧标记。

## 网络与工作台

开发机浏览器必须能访问设备 WebRTC URL。PineaCAM2 当前服务在 HTTP 8000 提供播放器/offer，在 WebSocket 8001 提供信令。把设备控制台的 URL（例如 `http://<设备 IPv4>:8000/`）粘贴到工作台的“松果 CAM”卡片并点击“连接”。

当前 Chromium 会把本机 ICE host 候选隐藏为随机 `.local` 名称，MaixPy 4.12.6 的 libdatachannel 会拒绝这种 answer SDP。工作台检测到设备 8000 URL 后改用 `/cam-player.html`：本机 `/api/cam/route` 只接受私有 IPv4，并用 UDP 路由查出访问设备所走的本地地址；播放器把 answer 中 `.local` 候选替换为该地址，再发给设备。它不会代理或转发视频帧。只有视频帧持续更新时，卡片才显示“实时画面”。

点击“断开”会移除播放器并关闭信令与 PeerConnection。只有视频帧持续更新时，卡片才显示“实时画面”；15 秒未收到首帧或收到视频后停帧超过 2.5 秒，播放器会关闭连接、清除画面并自动重试。直接使用非 8000 的 HTTP(S) 页面仍以 iframe 嵌入。不要将 RTSP URL 作为 iframe 地址。
