# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T07:03:19.014846+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:880f998d3ce3a24b040056a1`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=35.27s`
- **调用与 Token 消耗**：HTTP 调用 `31` 次（缓存复用 `0` 次），总 Token `81923` （prompt `70261` + completion `11662`）

## 二、核心指标汇总

### 1. 门控分类（extract / skip / defer）

- **整体准确率**：**19 / 20 (95.0%)**
- **超长预筛检查（`FGV2-019 topic_too_long` 零调用拦截）**：`True`

| Gold / Pred | extract | skip | defer | failed |
|---|---:|---:|---:|---:|
| **extract** | 13 | 0 | 1 | 0 |
| **skip** | 0 | 4 | 0 | 0 |
| **defer** | 0 | 0 | 2 | 0 |

| 类别 | Precision | Recall | F1 |
|---|---:|---:|---:|
| `extract` | 100.0% | 92.9% | 96.3% |
| `skip` | 100.0% | 100.0% | 100.0% |
| `defer` | 66.7% | 100.0% | 80.0% |

### 2. 三元组抽取质量（Strict vs Relaxed 对齐）

| 评估模式 | Valid Precision | Core Recall | F1 | Topic Core Hit Rate | TP(core) | TP(acc) | Pred Total | Gold Core | 实体对命中但谓词不同 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `strict` | 44.1% | 40.5% | 42.2% | 10/14 (71.4%) | 15 | 0 | 34 | 37 | 0 |
| `relaxed` | 61.8% | 56.8% | 59.2% | 12/14 (85.7%) | 21 | 0 | 34 | 37 | 0 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 7.6413s | 2 / 5539 | 1/1/1 (gold 2) | 1/1/1 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 9.6203s | 2 / 4353 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 9.4648s | 2 / 4444 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `defer` (MISMATCH) | 2.3557s | 1 / 2162 | 0/0/0 (gold 3) | 0/0/0 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 9.4203s | 2 / 4994 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 9.445s | 2 / 4192 | 1/1/2 (gold 2) | 2/2/2 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 9.2762s | 2 / 4190 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 9.4821s | 2 / 5253 | 1/1/2 (gold 3) | 1/1/2 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 8.5975s | 2 / 4280 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 7.6562s | 2 / 4202 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 9.9744s | 2 / 7270 | 0/0/2 (gold 2) | 2/2/2 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 10.4194s | 2 / 7148 | 0/0/3 (gold 2) | 1/1/3 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 9.8332s | 2 / 9047 | 1/1/3 (gold 3) | 3/3/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 10.5266s | 2 / 6714 | 0/0/3 (gold 3) | 0/0/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.8386s | 1 / 1873 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.3163s | 1 / 2316 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.898s | 1 / 1943 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.9374s | 1 / 2003 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0005s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.6413s` | HTTP `2` | Tokens `5539`
- 程序实体拦截：`{"entity:param_set": "程序拒绝：实体身份或命名不合法", "entity:rtl_alt": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：PARAM_SET 设置参数无效[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict), 设置 target_system 为目标系统 ID[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r2`] `(设置 target_system 为目标系统 ID) -[mitigates]-> (PARAM_SET 设置参数无效)`：回帖指出消息的 target_system 为 0，需按 MAVLink ID 分配设置正确的目标系统 ID。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MAVLink) -[reports_fault]-> (MAVLink 参数设置未生效)` — 用户在 Java 中通过 MAVLink msg_param_set 发送 RTL_ALT 字节设置参数时未生效（且 target_system 为 0）。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.6203s` | HTTP `2` | Tokens `4353`
- 实体对齐（relaxed）：Cube Orange[product] ≈ Cube Orange[product] (exact_or_compat_alias), 启用DTM/HDT等NMEA语句[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), NMEA GPS反复断连重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict), NMEA GPS[component] ≈ 外置 GPS 接收机[component] (topic_phrase)
- **模型输出三元组**：
  - [命中 core `r1`] `(NMEA GPS) -[reports_fault]-> (NMEA GPS反复断连重连)`：外部NMEA GPS接入飞控后GPSSTATE反复变为3又丢失，数秒后重连再断开。
  - [未匹配] `(RS232转UART转换器) -[connected_to]-> (Cube Orange)`：RS232转UART转换器的UART输出接到飞控Telem1，波特率115200。
  - [命中 core `r2`] `(启用DTM/HDT等NMEA语句) -[mitigates]-> (NMEA GPS反复断连重连)`：仅发送GGA数据流不足，需启用DTM、HDT等其他NMEA语句后问题解决。
- **未命中 Gold 核心三元组**：
  - `r3`: `(Cube Orange) -[compatible_with]-> (NMEA)` — Cube Orange 与 Holybro Pixhawk 6X 通过 TELEM1 串口接收外置 GPS 的 NMEA 协议数据。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.4648s` | HTTP `2` | Tokens `4444`
- 实体对齐（relaxed）：刷写非 mini 版对应固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), SpeedyBee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：SpeedyBee F405 Wing Mini 在 ArduPlane 下 S1/S2 舵机正常，但 S3 至 S9 输出无信号（电压接近 0V），换用 INAV 后所有引脚正常。
  - [命中 core `r2`] `(刷写非 mini 版对应固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：刷写与 SpeedyBee F405 Wing（非 mini）对应的正确固件后，S3-S9 舵机输出恢复正常。
  - [未匹配] `(ArduPlane) -[compatible_with]-> (SpeedyBee F405 Wing Mini)`：需使用 SpeedyBee F405 Wing（非 mini）对应的 ArduPlane 固件才能在 F405 Wing Mini 上正常驱动 S3-S9 输出。
- **未命中 Gold 核心三元组**：
  - `r3`: `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (INAV)` — 发帖人实测刷写 INAV 固件时 SpeedyBee F405 Wing Mini 的 S1–S9 全部通道均可正常输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `defer` (`no_usable_information`) | 耗时 `2.3557s` | HTTP `1` | Tokens `2162`
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。
  - `r2`: `(ArduPlane) -[compatible_with]-> (FrSky F-Port)` — 发帖人及回帖开发者均确认在 ArduPlane（及 Matek H743）上可正常使用 FrSky F-Port 协议。
  - `r3`: `(ArduPlane) -[compatible_with]-> (FrSky S-Port)` — 发帖人实测 ArduPlane 搭配 Matek H743 可使 FrSky S-Port 正常通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.4203s` | HTTP `2` | Tokens `4994`
- 实体对齐（relaxed）：SpeedyBee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), UART6 跳线配置[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict), UART6 顶部焊盘不可用[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing) -[reports_fault]-> (UART6 顶部焊盘不可用)`：用户反映 SpeedyBee F405 Wing 顶部 UART6 焊盘无 5V 且不确定 TX6/RX6 是否可用，文档说明含糊。
  - [命中 core `r2`] `(UART6 跳线配置) -[mitigates]-> (UART6 顶部焊盘不可用)`：回复指出 TX6/RX6 默认由无线模块占用，需移动无线板背面的 UART6 跳线才能使用顶部焊盘；用户桥接跳线后仍不工作。
  - [未匹配] `(UART6) -[connected_to]-> (SpeedyBee F405 Wing)`：UART6 位于 SpeedyBee F405 Wing 顶部焊盘，默认连接无线模块，可通过跳线切换至外部焊盘。
- **未命中 Gold 核心三元组**：
  - `r3`: `(GPS 模块) -[connected_to]-> (SpeedyBee F405 Wing)` — SpeedyBee F405 Wing 配备专用 GPS 端口 TX3/RX3（已有 GPS 接入），用户还尝试将第二路 GPS 接至 UART6 焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.445s` | HTTP `2` | Tokens `4192`
- 实体对齐（relaxed）：OFFBOARD 模式切换被拒绝并自动切至 ALTCTL[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD 模式切换被拒绝并自动切至 ALTCTL)`：在动捕房间中通过MAVSDK发送视觉位置估计与位置/速度设定点后，PX4拒绝切换OFFBOARD模式并自动切到ALTCTL。
  - [命中 core `r2`] `(MAVSDK) -[applied_to]-> (PX4)`：使用MAVSDK Python API向PX4发送mocap视觉位置估计和位置/速度NED设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.2762s` | HTTP `2` | Tokens `4190`
- 实体对齐（relaxed）：相机拍照图标过多导致 QGC 变慢[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), Siyi MK15[product] ≈ SIYI MK15[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (相机拍照图标过多导致 QGC 变慢)`：QGC Android 版在 Siyi MK15 上执行 survey 航线时，相机拍照图标过多导致应用变慢、视频流卡顿。
  - [命中 core `r2`] `(QGroundControl) -[compatible_with]-> (Siyi MK15)`：用户使用最新 Android 版 QGC 运行在 Siyi MK15 遥控器上，手动飞行时一切正常。
  - [未匹配] `(关闭相机拍照图标显示) -[mitigates]-> (相机拍照图标过多导致 QGC 变慢)`：用户提出关闭地图上相机拍照图标的生成，以避免图标过多导致 QGC 变慢。
- **未命中 Gold 核心三元组**：
  - `r3`: `(QGroundControl) -[applied_to]-> (Cube Orange)` — SIYI MK15 上的 QGroundControl 用于控制搭载 ArduPilot 4.07 的 Cube Orange 飞控。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.4821s` | HTTP `2` | Tokens `5253`
- 实体对齐（relaxed）：在 rc.board_sensors 中添加启动命令并加载驱动[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict), MPU9250[component] ≈ MPU9250[component] (exact_or_compat_alias), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(MPU9250) -[connected_to]-> (SPI5 EXTERNAL1)`：外部 SPI 传感器 MPU9250 通过 fmu-v5 的 SPI5 EXTERNAL1 总线连接。
  - [命中 core `r2`] `(在 rc.board_sensors 中添加启动命令并加载驱动) -[applied_to]-> (PX4)`：通过向 rc.board_sensors 添加 mpu9250 启动命令并在 multicopter.cmake 中加载驱动，将新 SPI 传感器接入 PX4。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MPU9250) -[connected_to]-> (Pixhawk 4 (FMUv5))` — 在 PX4 FMUv5（Pixhawk 4）板级硬件上通过引出的外部 SPI5 EXTERNAL1 总线端口连接外置 MPU9250 IMU。
  - `r3`: `(MPU9250) -[compatible_with]-> (SPI)` — MPU9250 惯性测量传感器通过 SPI 总线协议与飞控通信。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.5975s` | HTTP `2` | Tokens `4280`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), 切换 Offboard 时无人机突跳[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), VelocityNedYaw 设定点[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(MAVSDK) -[reports_fault]-> (切换 Offboard 时无人机突跳)`：使用 MAVSDK/Python 在飞行中启用 offboard 模式时，无人机出现数米侧向和下降的突跳。
  - [未匹配] `(PositionNedYaw 设定点) -[applied_to]-> (切换 Offboard 时无人机突跳)`：在启用 offboard 前使用 PositionNedYaw 设定点，触发无人机突跳。
  - [命中 core `r2`] `(VelocityNedYaw 设定点) -[mitigates]-> (切换 Offboard 时无人机突跳)`：改用 VelocityNedYaw(0,0,0,yaw) 设定点后，飞行中切换 offboard 模式变得平滑。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 实机飞行中先发送 PositionNedYaw 再切入 PX4 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。
  - `r3`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 使用 MAVSDK Python 异步接口向 PX4 发送 offboard 位置或速度设定点以执行空中模式切换。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.6562s` | HTTP `2` | Tokens `4202`
- 实体对齐（relaxed）：新建Windows用户账户运行QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC启动无GUI且后台进程占用CPU[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC启动无GUI且后台进程占用CPU)`：QGroundControl在Windows 10上启动后无GUI，仅后台任务占用约30% CPU，并提示已有实例运行。
  - [未匹配] `(Qt5Sql.dll) -[reports_fault]-> (QGC启动无GUI且后台进程占用CPU)`：事件查看器显示QGC启动故障的故障模块为Qt5Sql.dll。
  - [命中 core `r2`] `(新建Windows用户账户运行QGC) -[mitigates]-> (QGC启动无GUI且后台进程占用CPU)`：用户通过新建第二个Windows用户账户并在该账户下运行QGC，作为规避启动故障的方法。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.9744s` | HTTP `2` | Tokens `7270`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 调整转向速率前馈增益[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), 慢速车辆路径摆动[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_relaxed_single)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (慢速车辆路径摆动)`：ArduRover 在极慢速拖拉机直线行驶时转向输出叠加高频噪声，形成轻微路径摆动。
  - [命中 core `r2`] `(调整转向速率前馈增益) -[mitigates]-> (慢速车辆路径摆动)`：将 ATC_STR_RAT_FF 从 0.7 提高到 2.8 后显著改善了直线行驶的平直度，解决了路径摆动问题。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.4194s` | HTTP `2` | Tokens `7148`
- 实体对齐（relaxed）：ArduPilot[software] ≈ ArduPilot[software] (exact_or_compat_alias), IIC接线改造与参数配置[method] ≈ 配置 ArduPilot AVOID 与 RNGFND1 参数接入 TF-Luna[method] (phrase_strict), PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna通过IIC接口连接PixHawk1飞控，需将pin-4和pin-5接地并交换SDA/SCL线序。
  - [未匹配] `(TF-Luna) -[compatible_with]-> (ArduPilot)`：TF-Luna在ArduPilot固件中通过RNGFNDx_TYPE=25等参数配置为IIC测距传感器使用。
  - [未匹配] `(IIC接线改造与参数配置) -[mitigates]-> (Bad LiDAR Health)`：通过改造IIC接线并正确配置参数可排查Bad LiDAR Health错误。
- **未命中 Gold 核心三元组**：
  - `r3`: `(Benewake TF-Luna) -[compatible_with]-> (I2C)` — Benewake TF-Luna 默认串口外可通过将 Pin5 接地切换至 I2C 总线通信（支持地址 0x08/0x09 级联）。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.8332s` | HTTP `2` | Tokens `9047`
- 实体对齐（relaxed）：GPS 无卫星锁定[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 室外等待 GPS 初始化锁定[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias), u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS 无卫星锁定)`：u-blox Neo-M8N 在 PX4 上 gps status 显示 fix_type 0、satellites_used 0，无法锁定卫星。
  - [命中 core `r2`] `(室外等待 GPS 初始化锁定) -[mitigates]-> (GPS 无卫星锁定)`：在室外开阔处等待两到三分钟让 GNSS 设备完成初始化后，GPS 成功锁定，问题解决。
  - [命中 core `r3`] `(u-blox Neo-M8N) -[compatible_with]-> (PX4)`：PX4 通过 UBX 协议在 /dev/ttyS0 上与 u-blox Neo-M8N 正常通信，gps status 显示 status OK。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.5266s` | HTTP `2` | Tokens `6714`
- 实体对齐（relaxed）：Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), FrSky R-XSR[product] ≈ FrSky R-XSR[component] (exact_or_compat_alias), Spektrum SPM4650[product] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(Spektrum SPM4650) -[connected_to]-> (Pixhawk 4 DSM/SBUS RC 端口)`：帖子提出将 SPM4650 的 S 接端口引脚2(SBUS信号)、+ 接引脚4(VDD_3V3_SPEKTRUM)、- 接引脚5(GND)。
  - [未匹配] `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4 DSM/SBUS RC 端口)`：回帖建议 R-XSR 使用 GND、+5V 和 SBUS_OUT 三根线接到 Pixhawk 的 DSM/SBUS RC 或 PPM RC 端口。
  - [未匹配] `(按端口引脚定义将接收机信号/电源/地线接到 DSM/SBUS RC 端口) -[applied_to]-> (Pixhawk 4)`：依据 Pixhawk 4 端口引脚定义重新接线接收机，用于完成 Spektrum/FrSky 接收机与飞控的连接配置。
- **未命中 Gold 核心三元组**：
  - `r1`: `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)` — 回帖明确指出应将 FrSky R-XSR 的 GND、+5V 与 SBUS_OUT（而非 SBUS_IN）接至 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 接口（S-Port 仅在需遥测时使用）。
  - `r2`: `(FrSky R-XSR) -[compatible_with]-> (SBUS)` — FrSky R-XSR 同时支持 S.Bus 与 CPPM 信号输出（蓝灯常亮为 SBUS 模式，出厂默认为 CPPM 模式）。
  - `r3`: `(PX4) -[compatible_with]-> (Spektrum SPM4650)` — PX4 官方文档及 Pixhawk 4 的 DSM/SBUS 接口支持兼容 Spektrum DSM/SPM4650 等接收机（Pin2 信号、Pin4 3.3V、Pin5 GND）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.8386s` | HTTP `1` | Tokens `1873`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.3163s` | HTTP `1` | Tokens `2316`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.898s` | HTTP `1` | Tokens `1943`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.9374s` | HTTP `1` | Tokens `2003`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0005s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
