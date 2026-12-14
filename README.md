# TurnScope

[English guide](docs/English.md) · [MIT](LICENSE) · Python 3.10+ · Windows / Linux

**用三根数字采集线看清 RS-485 何时切回接收。** TurnScope 从 TX、RX、EN 的原始电平解码 UART，逐帧计算换向延迟和接收余量，生成可离线查看的交互式 HTML 与可用于回归测试的 JSON。

![虚构协议演示，第三次查询丢失帧头](docs/demo.png)

## 一分钟体验

克隆后在项目根目录运行。离线分析只需要 Python 标准库。

```sh
git clone https://github.com/liuwenyang/TurnScope.git
cd TurnScope
python -m turnscope demo
```

浏览器打开 `captures/latest/report.html`。左侧选 **Flagged**，查看第 3 和第 6 次交换。切换 **Turnaround** 看换向局部，切换 **Full frame** 查看整帧。

- 第 3 次模拟接收开启过晚，丢失第一个字节。界面显示的接收余量仍为正，因为测到的是第一个**可见**起始位。这就是还要校验协议的原因。
- 第 6 次长度正确，但异或值被故意改错。演示一共八次交换，预期两次异常。所有演示数据均由 [demo.py](turnscope/demo.py) 生成。

如果希望在任意目录运行，执行 `python -m pip install .`，之后可以直接用 `turnscope demo`。

## 接线与第一份报告

分析仪与被测电路共地。先断电，核对分析仪输入范围，只并接收发器的逻辑侧。不要将普通数字输入直接接到 A/B 差分总线或电源。隔离设备不要跨隔离边界连接地线。

| 默认通道 | 测点 | 解释 |
| --- | --- | --- |
| D0 | 主控 TX / 收发器 DI | 发出的字节 |
| D1 | 主控 RX / 收发器 RO | 实际能收到的字节 |
| D2 | EN / DE | 高电平发送，低电平接收 |

当前解码假定非反相 8N1、低位先发、空闲高。一个完整 EN 高脉冲对应一次请求，EN 下降沿到下一个上升沿之间的数据视为一次回复。采集开始和结束时 EN 应为低，保留完整回复和一段空闲时间。建议每位至少 10 个采样点。

### 方法一 · 导入 CSV

从采集软件导出 **原始数字电平 CSV**。第一列单位为秒，后面每列为 0 或 1。支持等间隔数据和仅记录电平变化的数据，可带以 Time 开头的标题行。请勿使用协议解码表或直接输入 .sal 文件。

```sh
python -m turnscope trace.csv --baud 460800 --channels 0,1,2 --out captures/bench
python -m turnscope trace.csv --baud 115200 --protocol modbus --min-margin 15 --strict --out captures/check
```

`--channels` 按 TX、RX、EN 顺序给出列序号，从时间列之后的第 0 列算起。示例中的 15 μs 仅是自选报警阈值。已有报告会被同名覆盖，建议每次使用独立输出目录。

### 方法二 · sigrok 采集或回放

单独安装 [sigrok-cli](https://sigrok.org/wiki/Sigrok-cli)，检查 `sigrok-cli --scan`。仅支持每个采样点一个字节的数字输出，D0 是最低位。关闭占用设备的其他软件。以下命令不会替你给下位机发送请求，请在采集期间运行自己的台架程序。

```sh
python -m turnscope capture --driver fx2lafw --rate 12000000 --seconds 3 --baud 460800 --out captures/run1
python -m turnscope captures/run1/capture.bin --rate 12000000 --baud 460800 --out captures/replay
```

### 方法三 · Logic 2 可选适配

仅在有权使用且受支持的设备上，按 [官方文档](https://saleae.github.io/logic2-automation/) 启用本地 Automation Server。只连接一台真实分析仪，使用 D0、D1、D2。程序通过本机 10430 端口导出原始数据。使用结束后可关闭该服务。第三方软件、驱动和固件均不随本项目分发。

```sh
python -m pip install ".[logic2]"
python -m turnscope logic2 --rate 12000000 --seconds 3 --baud 460800 --out captures/run2
```

### 可选联动与自动判定

在两种实时模式的命令**最后**追加 `--trigger python my_bench_test.py`，会在启动采集约 0.6 秒后执行一次你指定的本地命令。该延迟不能保证仪器已经就绪。仅使用自己核对过的测试程序，设备动作和安全由调用者控制。默认不执行外部测试，不主动写串口。实时采集上限为 60 秒和 1.28 亿采样点，采样率取决于设备。

| 指标 | 计算方法 |
| --- | --- |
| EN delay | EN 下降沿 −（TX 最后一个字节起始沿 + 10 / 波特率） |
| RX margin | RX 第一个可见起始沿 − EN 下降沿 |

测量采用秒转微秒，零点是根据配置波特率估算的停止位末端。采样分辨率、时钟偏差和毛刺都会影响结果。负延迟提示提前释放。逻辑侧无法单独证明 A/B 上的差分幅度或对端的真实起发时刻。

默认 `uart` 检查空包、停止位、提前释放及可选余量。它无法发现所有缺字节。可选 `modbus` 对单播 RTU 检查基本长度、CRC、地址、功能码及异常响应，当前仅支持 8N1，不检查所有 PDU 字段、广播或帧间静默。自定义协议参考 [protocols.py](turnscope/protocols.py) 中的 `demo_check` 与 `describe`，将校验函数注册到 `CHECKS`。

- 默认生成 `report.json` 和 `report.html`。退出码 0 表示已完成分析，1 表示运行或数据错误。使用 `--strict` 时有异常返回 2，参数错误也可能返回 2，自动化时请检查本轮报告是否生成。
- 报告包含原始字节与波形。默认在本地处理，不自动上传。请勿提交真实设备日志、私有协议、密钥或带标识信息的截图。
- 运行 `python -m unittest discover -s tests -v`。离线测试使用合成数据和模拟接口。不同硬件的采样率、驱动和触发时序需单独验证。

## 项目边界

首版专注于数字侧半双工诊断，不提供通用示波器、固件或设备控制指令。欢迎提交可用合成数据复现的问题。请附 Python 版本、命令、预期结果和最小示例。
