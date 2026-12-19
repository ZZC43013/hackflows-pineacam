# Hackflows · 松果 CAM

适用于 PineaCam / MaixCAM2。板端使用 MaixPy，电脑端串口桥使用 Python。视频、串口桥和 IO 服务可以分别启动。仅在可信局域网运行，视频端口无认证，IO 服务使用明文 HTTP。

## 无线串口

1. 电脑和设备连接同一局域网。在设备网络设置中查看 WLAN IPv4。先用 `ssh root@设备IP` 核对主机指纹并登录一次，退出后再启动串口桥。
2. 在仓库根目录执行以下命令。将最后的示例 IP 替换为设备地址，按提示输入 SSH 密码。

```sh
python -m pip install -r host/requirements.txt
python host/uart2_lan.py 192.168.1.20
```

3. 打开 [本机串口窗口](http://127.0.0.1:3457/)，查看 RX 和 TX，使用 HEX 或 UTF-8 发送。Ctrl+C 关闭桥。主机脚本通过 SSH 加载 [板端串口程序](device/uart2_stream.py)，无需手工安装。连接中断后每 4 秒重试。板端每 5 秒通过 SSH 发送心跳，电脑端 15 秒未收到消息会断开重连。板端 20 秒未收到心跳应答会恢复串口设置并退出。心跳不会写入串口。更新时请一起更新 host 和 device，重启桥后生效。

实机双排接口丝印 **U2T = B0，U2R = B1**，对应 UART2、`/dev/ttyS2`、115200 8N1。桥独占该串口，不要同时启用 IO 服务的同一串口配置。UART4 由 Maix Comm Protocol 使用。TX 日志仅包含经此桥写入的数据。

| 本机接口 | 调用方式 |
| --- | --- |
| GET /events?after=0 | 返回 online、rx、tx、seq 和 events。每条为 [序号, Unix 毫秒, RX 或 TX, HEX]。保留最近 2048 条，每次最多 128 条。下次传最后一条实际读到的序号。桥重启后从 0 开始。 |
| POST /send | 原始二进制 1–1024 字节。Content-Type 为 application/octet-stream，Origin 为 http://127.0.0.1:3457。HTTP 200 仅表示桥接受请求，应核对 TX 和设备应答。 |

## 视频与 IO

- [WebRTC 安装与启动](device/pineacam-webrtc/README.md) · 将整个应用目录部署到 /maixapp/apps/pineacam-webrtc/。启动后在 [Hackflows 工作台](https://github.com/ZZC43013/hackflows-workbench) 输入 http://设备IP:8000/。信令使用 8001，视频通过 UDP 直连。若设备显示 0.0.0.0，请换成 WLAN IP。
- [IO 服务](device/pineacam-io-service/README.md) · 8002 端口，需单独配置令牌。已验证健康检查、鉴权和 A6 电平回读。外接总线配置默认关闭，SPI、PWM 和 IO 服务内的 UART 接口未做实物验收。无线串口桥不依赖该服务。

## 复测

电脑端运行 `python -m unittest discover -s tests`，模拟 SSH 通道验证 HTTP 接口，不访问硬件。

硬件回环前先断开其他外设，仅短接 U2T 与 U2R。可通过串口窗口发送 HEX 并核对 RX。也可先关闭桥，将 [回环脚本](device/uart_loopback.py) 复制到板端，执行 `python3 uart_loopback.py ttyS2`。测试后拆除短接线。

开发阶段真机记录：MaixPy 4.12.6，H.264 640×480 播放通过。板端回环及 Wi-Fi 串口桥回环各 5 组 × 64 字节，逐字节一致。未测试长时间满速传输。

## 仓库约定

仅维护 main，按功能导入验收成果。开发、临时文件和设备凭据留在仓库外。
