# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T06:58:27.925212+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:d7aa90b6a3cc391b7b637464`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=36.2544s`
- **调用与 Token 消耗**：HTTP 调用 `31` 次（缓存复用 `0` 次），总 Token `81317` （prompt `69408` + completion `11909`）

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
| `strict` | 36.1% | 32.4% | 34.2% | 10/14 (71.4%) | 12 | 1 | 36 | 37 | 0 |
| `relaxed` | 41.7% | 37.8% | 39.7% | 11/14 (78.6%) | 14 | 1 | 36 | 37 | 0 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 8.3697s | 2 / 5759 | 1/1/2 (gold 2) | 1/1/2 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 9.0996s | 2 / 4277 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 9.0013s | 2 / 4288 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `defer` (MISMATCH) | 1.9793s | 1 / 2109 | 0/0/0 (gold 3) | 0/0/0 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 8.7375s | 2 / 4911 | 2/3/3 (gold 3) | 2/3/3 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 9.0367s | 2 / 4247 | 1/1/3 (gold 2) | 1/1/3 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 8.0856s | 2 / 3980 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 10.3902s | 2 / 5535 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 9.6289s | 2 / 4410 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 7.8147s | 2 / 4136 | 1/1/3 (gold 2) | 1/1/3 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 8.5264s | 2 / 6779 | 0/0/1 (gold 2) | 0/0/1 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 11.1107s | 2 / 7273 | 0/0/3 (gold 2) | 1/1/3 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 9.0769s | 2 / 8988 | 1/1/3 (gold 3) | 2/2/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 11.264s | 2 / 6683 | 0/0/3 (gold 3) | 0/0/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 2.1021s | 1 / 1835 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.3169s | 1 / 2269 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.9925s | 1 / 1896 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.8827s | 1 / 1942 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0003s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.3697s` | HTTP `2` | Tokens `5759`
- 程序实体拦截：`{"entity:param_set": "程序拒绝：实体身份或命名不合法", "entity:rtl_alt": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), 以参数名作为 param_id 并设置 target_system[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict), PARAM_SET 参数设置无效[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r2`] `(以参数名作为 param_id 并设置 target_system) -[mitigates]-> (PARAM_SET 参数设置无效)`：回帖指出 param_id 应直接使用参数名，并需设置正确的 target_system 而非 0。
  - [未匹配] `(以参数名作为 param_id 并设置 target_system) -[applied_to]-> (MAVLink)`：通过 MAVLink PARAM_SET 消息以参数名作为 param_id 来设置 ArduPilot 参数。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MAVLink) -[reports_fault]-> (MAVLink 参数设置未生效)` — 用户在 Java 中通过 MAVLink msg_param_set 发送 RTL_ALT 字节设置参数时未生效（且 target_system 为 0）。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0996s` | HTTP `2` | Tokens `4277`
- 实体对齐（relaxed）：Cube Orange[product] ≈ Cube Orange[product] (exact_or_compat_alias), 启用DTM/HDT等NMEA语句流[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), GPS信号反复丢失重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict), NMEA GPS[protocol] ≈ NMEA[protocol] (substring_relaxed)
- **模型输出三元组**：
  - [未匹配] `(NMEA GPS) -[reports_fault]-> (GPS信号反复丢失重连)`：外部NMEA GPS经RS232转UART接入飞控后，GPSSTATE反复在3与丢失之间切换。
  - [命中 core `r2`] `(启用DTM/HDT等NMEA语句流) -[mitigates]-> (GPS信号反复丢失重连)`：发帖人确认仅发送GGA不够，需启用DTM、HDT等其他NMEA语句流后问题解决。
  - [未匹配] `(RS232转UART转换器) -[connected_to]-> (Cube Orange)`：RS232转UART转换器的UART输出接到飞控telem1口，波特率115200。
- **未命中 Gold 核心三元组**：
  - `r1`: `(外置 GPS 接收机) -[reports_fault]-> (NMEA GPS 通信反复断开重连)` — 外置 GPS 经 RS232 转 UART 接至 TELEM1 仅输出 1Hz/5Hz GGA 语句时，在 Cube Orange 与 Holybro Pixhawk 6X 上每隔数秒反复断连重连。
  - `r3`: `(Cube Orange) -[compatible_with]-> (NMEA)` — Cube Orange 与 Holybro Pixhawk 6X 通过 TELEM1 串口接收外置 GPS 的 NMEA 协议数据。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0013s` | HTTP `2` | Tokens `4288`
- 实体对齐（relaxed）：刷写非 mini 版 F405 Wing 固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), SpeedyBee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：SpeedyBee F405 Wing Mini 在 ArduPlane 下 S1/S2 舵机正常，但 S3 及之后输出引脚电压接近 0V，舵机无动作。
  - [命中 core `r2`] `(刷写非 mini 版 F405 Wing 固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：用户通过刷写与 F405 Wing（非 mini）对应的正确固件解决了 S3 以后输出无信号的问题。
  - [未匹配] `(刷写非 mini 版 F405 Wing 固件) -[applied_to]-> (SpeedyBee F405 Wing Mini)`：正确固件应使用同板非 mini 版本的固件，而非名为 F405 Mini 的另一板固件。
- **未命中 Gold 核心三元组**：
  - `r3`: `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (INAV)` — 发帖人实测刷写 INAV 固件时 SpeedyBee F405 Wing Mini 的 S1–S9 全部通道均可正常输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `defer` (`no_usable_information`) | 耗时 `1.9793s` | HTTP `1` | Tokens `2109`
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。
  - `r2`: `(ArduPlane) -[compatible_with]-> (FrSky F-Port)` — 发帖人及回帖开发者均确认在 ArduPlane（及 Matek H743）上可正常使用 FrSky F-Port 协议。
  - `r3`: `(ArduPlane) -[compatible_with]-> (FrSky S-Port)` — 发帖人实测 ArduPlane 搭配 Matek H743 可使 FrSky S-Port 正常通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.7375s` | HTTP `2` | Tokens `4911`
- 实体对齐（relaxed）：移动无线板背面 UART6 跳线以启用顶部焊盘[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict), Speedy Bee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), UART6 顶部焊盘无 5V/TX6/RX6 信号[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedy Bee F405 Wing) -[reports_fault]-> (UART6 顶部焊盘无 5V/TX6/RX6 信号)`：用户反映 Speedy Bee F405 Wing 顶部 UART6 焊盘上没有 5V，也不确定 TX6/RX6 是否有信号，文档说明含糊。
  - [命中 core `r2`] `(移动无线板背面 UART6 跳线以启用顶部焊盘) -[mitigates]-> (UART6 顶部焊盘无 5V/TX6/RX6 信号)`：回复指出 TX6/RX6 默认由无线板占用，需移动无线板背面的 UART6 跳线才能使用顶部焊盘连接。
  - [命中 acceptable `a1`] `(移动无线板背面 UART6 跳线以启用顶部焊盘) -[applied_to]-> (Speedy Bee F405 Wing)`：该方法应用于 Speedy Bee F405 Wing 飞控，通过跳线切换 UART6 到顶部焊盘。
- **未命中 Gold 核心三元组**：
  - `r3`: `(GPS 模块) -[connected_to]-> (SpeedyBee F405 Wing)` — SpeedyBee F405 Wing 配备专用 GPS 端口 TX3/RX3（已有 GPS 接入），用户还尝试将第二路 GPS 接至 UART6 焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0367s` | HTTP `2` | Tokens `4247`
- 实体对齐（relaxed）：OFFBOARD 模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD 模式切换被拒绝)`：在动捕环境中通过MAVSDK发送视觉位置估计与位置速度设定点后，PX4拒绝切换OFFBOARD模式并自动切回ALTCTL。
  - [未匹配] `(set_position_velocity_ned 位置速度设定点发送) -[applied_to]-> (OFFBOARD 模式切换被拒绝)`：用户通过offboard.set_position_velocity_ned以超过2Hz发送位置与速度设定点，试图满足OFFBOARD模式要求但未成功。
  - [未匹配] `(VisionPositionEstimate 视觉位置估计消息) -[applied_to]-> (PX4)`：用户使用mocap.set_vision_position_estimate向PX4发送VisionPositionEstimate视觉位置估计，并确认其准确发布。
- **未命中 Gold 核心三元组**：
  - `r2`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 用户使用 MAVSDK Python 的 set_vision_position_estimate 与 set_position_velocity_ned 接口向 PX4 发送动捕定位与离线控制设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.0856s` | HTTP `2` | Tokens `3980`
- 实体对齐（relaxed）：QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), Siyi MK15[product] ≈ SIYI MK15[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(QGroundControl) -[reports_fault]-> (相机拍照图标累积导致应用变慢)`：QGC Android 版在测绘任务中随相机拍照图标增多而变慢、视频流卡顿。
  - [命中 core `r2`] `(QGroundControl) -[compatible_with]-> (Siyi MK15)`：用户使用最新 Android 版 QGC 运行在 Siyi MK15 遥控器上。
  - [未匹配] `(关闭地图相机拍照图标显示) -[mitigates]-> (相机拍照图标累积导致应用变慢)`：用户提出关闭地图上相机拍照图标的生成以缓解应用变慢。
- **未命中 Gold 核心三元组**：
  - `r1`: `(QGroundControl) -[reports_fault]-> (测绘任务中 Android 端 QGC 卡顿及图传掉帧)` — 运行在 SIYI MK15 上的 Android 版 QGroundControl 在执行测绘拍照航线 4–6 分钟后因地图生成大量相机图标而持续变慢且图传卡顿（纯手动飞行 30 分钟以上正常）。
  - `r3`: `(QGroundControl) -[applied_to]-> (Cube Orange)` — SIYI MK15 上的 QGroundControl 用于控制搭载 ArduPilot 4.07 的 Cube Orange 飞控。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.3902s` | HTTP `2` | Tokens `5535`
- 实体对齐（relaxed）：MPU9250[component] ≈ MPU9250[component] (exact_or_compat_alias), 在 rc.board_sensors 中添加 mpu9250 启动命令[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(MPU9250) -[connected_to]-> (SPI5 EXTERNAL1)`：david_s5 确认 fmu-v5 上对外暴露的外部 SPI 端口为 SPI5 EXTERNAL1，MPU9250 可接在该总线上。
  - [命中 core `r2`] `(在 rc.board_sensors 中添加 mpu9250 启动命令) -[applied_to]-> (PX4)`：用户在 rc.board_sensors 中添加 'mpu9250 -R 8 -S start' 以在 PX4 中启用外部 SPI 的 MPU9250 传感器。
  - [未匹配] `(在 multicopter.cmake 的 DRIVERS 段加载 mpu9250 驱动) -[applied_to]-> (MPU9250)`：用户将 imu/mpu9250 加入 multicopter.cmake 的 DRIVERS 段，使 PX4 构建时打包并加载该传感器驱动。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MPU9250) -[connected_to]-> (Pixhawk 4 (FMUv5))` — 在 PX4 FMUv5（Pixhawk 4）板级硬件上通过引出的外部 SPI5 EXTERNAL1 总线端口连接外置 MPU9250 IMU。
  - `r3`: `(MPU9250) -[compatible_with]-> (SPI)` — MPU9250 惯性测量传感器通过 SPI 总线协议与飞控通信。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.6289s` | HTTP `2` | Tokens `4410`
- 实体对齐（relaxed）：切入 Offboard 时位置突跳[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), 改用零速度设定点切入 Offboard[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(Offboard 模式) -[reports_fault]-> (切入 Offboard 时位置突跳)`：使用 MAVSDK/Python 在飞行中启用 offboard 模式时，无人机出现数米侧向与下坠的强烈突跳，仿真中正常。
  - [命中 core `r2`] `(改用零速度设定点切入 Offboard) -[mitigates]-> (切入 Offboard 时位置突跳)`：将初始设定点改为 VelocityNedYaw(0.0,0.0,0.0,yaw) 后，切入 offboard 模式过渡平滑，突跳消失。
  - [未匹配] `(改用零速度设定点切入 Offboard) -[applied_to]-> (Offboard 模式)`：该方法通过设置零速度设定点再启用 offboard 模式，实现飞行中平滑切入 offboard。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 实机飞行中先发送 PositionNedYaw 再切入 PX4 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。
  - `r3`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 使用 MAVSDK Python 异步接口向 PX4 发送 offboard 位置或速度设定点以执行空中模式切换。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.8147s` | HTTP `2` | Tokens `4136`
- 实体对齐（relaxed）：QGC重复实例报错[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict), 创建新Windows用户运行QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(QGroundControl) -[reports_fault]-> (QGC启动后无GUI且后台进程占用CPU)`：QGC在Windows 10上启动后仅后台进程运行并占用约30% CPU，无GUI也不显示在任务栏。
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC重复实例报错)`：未结束残留QGC进程时再次启动会报“An other Instance of QGC is already running”错误。
  - [未匹配] `(创建新Windows用户运行QGC) -[mitigates]-> (QGC启动后无GUI且后台进程占用CPU)`：用户通过在同一PC上创建第二个Windows用户并在该账户下运行QGC作为变通方案。
- **未命中 Gold 核心三元组**：
  - `r2`: `(在 Windows 新建第二个用户账号运行 QGC) -[mitigates]-> (QGC 启动无界面且后台高占用报错重复实例)` — 发帖人验证通过在同一台 Windows PC 新建第二个用户账号并登录运行 QGroundControl 可绕过该启动失败故障。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.5264s` | HTTP `2` | Tokens `6779`
- 程序实体拦截：`{"entity:atc_str_rat_ff": "程序拒绝：实体身份或命名不合法", "entity:psc_vel_ff": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 转向调参[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(转向调参) -[applied_to]-> (ArduRover)`：针对极慢速拖拉机调整 CRUISE_SPEED、CRUISE_THROTTLE、WP_SPEED、ATC_STR_RAT_MAX 与 ATC_STR_ACC_MAX 等转向与速度参数以改善循迹。
- **未命中 Gold 核心三元组**：
  - `r1`: `(ArduRover) -[reports_fault]-> (低速无人车直线循迹摆动与转向输出抖动)` — 在速度低于 1 km/h 的农用拖拉机平台上运行 ArduRover 4.7 时出现轻微路径摆动（wobby path）及转向舵机输出叠加抖动噪声。
  - `r2`: `(调高转向速率前馈 ATC_STR_RAT_FF 等控制参数) -[mitigates]-> (低速无人车直线循迹摆动与转向输出抖动)` — 发帖人已采纳实测确认：将转向速率前馈参数 ATC_STR_RAT_FF 从 0.7 提升至 2.8（并配合巡航速度与最大转向速率调整）显著提升直线走线稳定性并解决问题。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.1107s` | HTTP `2` | Tokens `7273`
- 实体对齐（relaxed）：ArduPilot[software] ≈ ArduPilot[software] (exact_or_compat_alias), TF-Luna IIC 接线改造与地址/参数配置方法[method] ≈ 配置 ArduPilot AVOID 与 RNGFND1 参数接入 TF-Luna[method] (phrase_strict), PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna 需将 pin-4 与 pin-5 同时接地并交换 SDA/SCL 线序后接入 PixHawk1 的 IIC 接口。
  - [未匹配] `(TF-Luna) -[compatible_with]-> (ArduPilot)`：TF-Luna 以 IIC 模式接入时在 ArduPilot 中设置 RNGFNDx_TYPE=25，并配置地址、量程与朝向参数。
  - [未匹配] `(TF-Luna IIC 接线改造与地址/参数配置方法) -[mitigates]-> (Bad LiDAR Health)`：出现 Bad LiDAR Health 或 Bad Proximity 时，应检查 IIC 接线改造与供电是否正常。
- **未命中 Gold 核心三元组**：
  - `r3`: `(Benewake TF-Luna) -[compatible_with]-> (I2C)` — Benewake TF-Luna 默认串口外可通过将 Pin5 接地切换至 I2C 总线通信（支持地址 0x08/0x09 级联）。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0769s` | HTTP `2` | Tokens `8988`
- 实体对齐（relaxed）：GPS 无法定位（fix_type=0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 户外开阔处等待 GPS 初始化[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias), u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS 无法定位（fix_type=0）)`：ublox Neo-M8N 在 PX4 上 gps status 显示协议 UBX、状态 OK，但 fix_type 为 0、satellites_used 为 0，无法获得定位。
  - [命中 core `r2`] `(户外开阔处等待 GPS 初始化) -[mitigates]-> (GPS 无法定位（fix_type=0）)`：在户外开阔处等待两到三分钟让 GNSS 设备完成初始化后，卫星数上升并成功获得定位。
  - [未匹配] `(户外开阔处等待 GPS 初始化) -[applied_to]-> (PX4)`：该排障方法应用于 PX4 飞控的 GPS 定位流程，通过 nsh gps status 观察卫星数变化。
- **未命中 Gold 核心三元组**：
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.264s` | HTTP `2` | Tokens `6683`
- 实体对齐（relaxed）：FrSky R-XSR[component] ≈ FrSky R-XSR[component] (exact_or_compat_alias), Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), Spektrum SPM4650[component] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(Spektrum SPM4650) -[connected_to]-> (SPKT/DSM RC 输入端口)`：SPM4650 的 S 接 Pixhawk 4 DSM 端口第2脚(SBUS信号)、+接第4脚(VDD_3V3_SPEKTRUM)、-接第5脚(GND)。
  - [未匹配] `(FrSky R-XSR) -[connected_to]-> (SPKT/DSM RC 输入端口)`：R-XSR 接收机仅需 GND、+5V 与 SBUS_OUT 三线接入 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 端口。
  - [未匹配] `(SPKT/DSM 端口接收机接线与信号模式配置) -[applied_to]-> (Pixhawk 4)`：通过自定义 JST-GH 接线并按 SBUS/CPPM 模式配置接收机，可将 Spektrum 或 FrSky 接收机接入 Pixhawk 4 的 SPKT/DSM 端口。
- **未命中 Gold 核心三元组**：
  - `r1`: `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)` — 回帖明确指出应将 FrSky R-XSR 的 GND、+5V 与 SBUS_OUT（而非 SBUS_IN）接至 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 接口（S-Port 仅在需遥测时使用）。
  - `r2`: `(FrSky R-XSR) -[compatible_with]-> (SBUS)` — FrSky R-XSR 同时支持 S.Bus 与 CPPM 信号输出（蓝灯常亮为 SBUS 模式，出厂默认为 CPPM 模式）。
  - `r3`: `(PX4) -[compatible_with]-> (Spektrum SPM4650)` — PX4 官方文档及 Pixhawk 4 的 DSM/SBUS 接口支持兼容 Spektrum DSM/SPM4650 等接收机（Pin2 信号、Pin4 3.3V、Pin5 GND）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.1021s` | HTTP `1` | Tokens `1835`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.3169s` | HTTP `1` | Tokens `2269`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.9925s` | HTTP `1` | Tokens `1896`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.8827s` | HTTP `1` | Tokens `1942`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0003s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
