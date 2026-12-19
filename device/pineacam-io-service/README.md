# 松果 CAM IO 服务（MaixCAM2）

本服务为 Hackflows 提供版本化、Bearer 认证的局域网 IO 接口。它与相机 WebRTC 服务独立运行，不申请相机 `busy` 锁。HTTP 请求在主线程串行处理，因为 MaixPy 的 pinmap/GPIO API 必须从主解释器线程调用。

## 当前接口

| 接口 | 行为 |
| --- | --- |
| `GET /api/v1/health` | 设备健康状态 |
| `GET /api/v1/capabilities` | API、节点、pinmap、profile 和占用状态 |
| `POST /api/v1/gpio/A6` | 设置板载系统状态灯并回读 |
| `GET /api/v1/uart/<profile>/read` | 受 profile 约束的串口轮询读取，返回 hex/base64 |
| `POST /api/v1/uart/<profile>/write` | 受 profile 和 `tx_allowed` 约束的串口发送 |
| `POST /api/v1/spi/<profile>/transfer` | 受 profile 约束的 SPI 全双工事务 |
| `POST /api/v1/pwm/<profile>` | PWM 端点；当前因 MaixPy API 未验证而拒绝 |

所有成功和错误响应都带 `v`、`service`、`source: live`、`session_id`、递增 `seq`、Unix 毫秒 `ts_ms`、`request_id`，并带 `data` 或结构化 `error`。二进制数据使用 `hex` 和 `base64`，不强行解释成 UTF-8。

## 安全边界

- 默认没有启用任何外接 UART/SPI/GPIO/PWM profile。节点存在或模块可导入不等于可以驱动外部线路。
- UART4、A21/A22、`/dev/ttyS4` 由 Maix Comm Protocol 使用，不能配置为应用端口。
- J3 只能高阻监听，禁止外部 TX 并驱；服务没有 J3 发送接口。
- A6 是唯一当前可直接控制的 pin，范围是整数 `0/1`，作用域是板载 LED，不用于给外部负载供电。
- PWM 的 MaixPy 模块、构造方法、定时器/通道和 pin 复用尚未在目标固件验证，所以 `/pwm/*` 当前返回失败，不伪装成功。
- 不提供任意 shell、任意设备节点、任意 pin 名或未经限制的 ioctl。请求体上限 4096 字节；UART/SPI 事务上限 4096 字节。

## 硬件 profile

服务从权限受限的本地文件读取 profile：

```text
/maixapp/modelbest/run/hackflows-io-profile.json
```

文件只用于明确硬件资源、总线配置和控制许可，不要放 token。profile 不存在时服务仍可运行，但外接 UART/SPI/PWM 都保持禁用。示例结构如下，示例中的端口、接线和 `control_enabled` 必须在实际硬件确认后由部署人员填写：

```json
{
  "uart": {
    "debug0": {
      "device": "/dev/ttyS5",
      "baudrate": 115200,
      "tx_allowed": false,
      "control_enabled": true,
      "connector": "confirmed connector and wiring"
    }
  },
  "spi": {
    "sensor0": {
      "device": "/dev/spidev2.1",
      "max_speed_hz": 1000000,
      "control_enabled": true,
      "connector": "confirmed connector, CS and mode"
    }
  },
  "pwm": {
    "motor0": {
      "pin": "confirmed pin",
      "channel": 0,
      "control_enabled": false
    }
  }
}
```

UART 读取示例：

```text
GET /api/v1/uart/debug0/read?max_bytes=256&timeout_ms=100
```

UART 发送和 SPI 传输请求可以使用：

```json
{"hex":"010203"}
```

SPI 还接受 `mode`（0–3）和 `speed_hz`；服务会限制在 profile 的最大频率以内。未启用 profile 时返回 `503` 和 `profile ... is not enabled`。

## 认证

服务要求至少 32 字符的 Bearer token。不要把 token 写进源码、文档、命令历史或日志。可在设备上通过权限受限的本地配置文件提供 token：

```sh
umask 077
mkdir -p /maixapp/modelbest/run
nano /maixapp/modelbest/run/hackflows-io.token
chmod 600 /maixapp/modelbest/run/hackflows-io.token
```

也可通过 `HACKFLOWS_IO_TOKEN` 环境变量注入。服务不打印 token。

## 部署与启动

将 `main.py` 复制到设备的新目录，例如 `/maixapp/apps/pineacam-io-service/`，不要覆盖已有目录或用户数据。设备需要使用支持 MaixPy `gpio`、`pinmap` API 的 MaixPy 4.12.6 环境。

```sh
cd /maixapp/apps/pineacam-io-service
python3 main.py
```

服务监听 `0.0.0.0:8002`。可用环境变量覆盖监听地址、端口、token 文件和 profile 文件路径：`HACKFLOWS_IO_HOST`、`HACKFLOWS_IO_PORT`、`HACKFLOWS_IO_TOKEN_FILE`、`HACKFLOWS_IO_PROFILE_FILE`。

## 使用 systemd 运行（MaixCAM2）

确认令牌和 main.py 已部署。随附的 [服务文件](hackflows-cam-io.service) 使用实测的 MaixPy 库路径，异常退出后等待 4 秒重启。先确认 8002 没有其他实例占用。如果正在使用同名临时服务，切换时先在板端运行 `systemctl stop hackflows-cam-io`。在板端应用目录执行以下命令。

```sh
cd /maixapp/apps/pineacam-io-service
install -m 0644 hackflows-cam-io.service /etc/systemd/system/
systemctl daemon-reload
systemctl start hackflows-cam-io
systemctl status hackflows-cam-io --no-pager
```

如需开机自启，另行执行 `systemctl enable hackflows-cam-io`。使用 `systemctl disable --now hackflows-cam-io` 可关闭自启并停止服务。

在已配置代理的工作台检查 `/api/cam-io/health` 和 `/api/cam-io/capabilities`，两者均应返回 HTTP 200 和 live 数据。若前者正常、后者报缺少 libonnxruntime.so.1，检查服务的 LD_LIBRARY_PATH 是否包含板上 MaixPy 的运行库目录。可用 `journalctl -u hackflows-cam-io -n 30` 查日志。

## 工作台调用

工作台只通过本机同源代理访问设备，Bearer token 保存在 Node 进程环境中，不发送给浏览器。代理路由包括：

- `GET /api/cam-io/health`
- `GET /api/cam-io/capabilities`
- `POST /api/cam-io/gpio/A6`
- `GET /api/cam-io/uart/<profile>/read`
- `POST /api/cam-io/uart/<profile>/write`
- `POST /api/cam-io/spi/<profile>/transfer`
- `POST /api/cam-io/pwm/<profile>`

工作台代理仍只接受本机客户端和私有 IPv4 设备地址；设备不可达时返回 `502`，配置缺失时返回 `503`。浏览器不直接连接 UART/SPI，也不持有设备 token。

前台运行时可按 `Ctrl+C` 停止；后台运行时用 `kill -TERM <PID>` 正常停止，服务会恢复 A6 原 pin function。不要用 `kill -9`。CAM 视频服务可继续独立运行。
