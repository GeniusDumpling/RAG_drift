# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T06:06:07.557143+00:00`
- **模型与策略**：`deepseek-v4.1-flash-economy` / `forum-graph-v2:f166878438b07a0f928059e5`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=38.5965s`
- **调用与 Token 消耗**：HTTP 调用 `31` 次（缓存复用 `0` 次），总 Token `76144` （prompt `65550` + completion `10594`）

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
| `strict` | 22.2% | 16.2% | 18.8% | 5/14 (35.7%) | 6 | 0 | 27 | 37 | 1 |
| `relaxed` | 37.0% | 24.3% | 29.4% | 8/14 (57.1%) | 9 | 1 | 27 | 37 | 1 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`['FGV2-008']`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 9.1445s | 2 / 5487 | 0/0/2 (gold 2) | 0/0/2 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 10.7281s | 2 / 3982 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 9.2311s | 2 / 3936 | 1/1/2 (gold 3) | 1/1/2 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `defer` (MISMATCH) | 3.627s | 1 / 2034 | 0/0/0 (gold 3) | 0/0/0 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 9.4587s | 2 / 4516 | 0/0/2 (gold 3) | 0/0/2 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 11.513s | 2 / 4176 | 0/0/3 (gold 2) | 0/0/3 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 8.0421s | 2 / 3471 | 1/1/2 (gold 3) | 1/1/2 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 10.7894s | 2 / 4918 | 0/0/0 (gold 3) | 0/0/0 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 9.7304s | 2 / 4128 | 0/0/3 (gold 3) | 0/0/3 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 8.494s | 2 / 3744 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 9.523s | 2 / 6505 | 0/0/1 (gold 2) | 1/1/1 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 9.3304s | 2 / 6518 | 1/1/1 (gold 2) | 1/1/1 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 10.0175s | 2 / 8752 | 0/0/3 (gold 3) | 1/1/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 12.7422s | 2 / 6335 | 0/0/3 (gold 3) | 1/2/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.7994s | 1 / 1747 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.5432s | 1 / 2196 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 5.6187s | 1 / 1825 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 4.5118s | 1 / 1874 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0006s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0002s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.1445s` | HTTP `2` | Tokens `5487`
- 程序实体拦截：`{"entity:rtl_alt": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), Mission Planner[software] ≈ Mission Planner[software] (exact_or_compat_alias), param_id 字节编码与 target_system 未设置问题[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(Mission Planner) -[supports]-> (MAVLink)`：Mission Planner 可显示参数名与值，但用户需通过 MAVLink 协议自行发送参数设置消息。
  - [未匹配] `(MAVLink PARAM_SET) -[reports_fault]-> (param_id 字节编码与 target_system 未设置问题)`：发送 PARAM_SET 时 param_id 字节编码看似正确但设置无效，原因是 target_system 为 0 未指定目标系统。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MAVLink) -[reports_fault]-> (MAVLink 参数设置未生效)` — 用户在 Java 中通过 MAVLink msg_param_set 发送 RTL_ALT 字节设置参数时未生效（且 target_system 为 0）。
  - `r2`: `(以参数名作为 param_id 并配置 target_system) -[mitigates]-> (MAVLink 参数设置未生效)` — 回帖说明 MAVLink PARAM_SET 无需数字序号而应传入参数名字符串作为 param_id，并需正确设置非零 target_system。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.7281s` | HTTP `2` | Tokens `3982`
- 实体对齐（relaxed）：GPS信号反复丢失重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict), NMEA数据流配置[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(ArduPilot) -[reports_fault]-> (GPS信号反复丢失重连)`：ArduPilot飞控通过TELEM1接收外部GPS的NMEA信号时，GPS状态反复丢失并在数秒后重连。
  - [未匹配] `(外部GPS接收机) -[connected_to]-> (ArduPilot)`：外部GPS的RS232信号经RS232转UART转换器接入飞控TELEM1串口。
  - [命中 core `r2`] `(NMEA数据流配置) -[mitigates]-> (GPS信号反复丢失重连)`：问题根因是GPS接收机仅输出GGA等部分语句，需启用DTM、HDT等更多NMEA数据流后信号才稳定。
- **未命中 Gold 核心三元组**：
  - `r1`: `(外置 GPS 接收机) -[reports_fault]-> (NMEA GPS 通信反复断开重连)` — 外置 GPS 经 RS232 转 UART 接至 TELEM1 仅输出 1Hz/5Hz GGA 语句时，在 Cube Orange 与 Holybro Pixhawk 6X 上每隔数秒反复断连重连。
  - `r3`: `(Cube Orange) -[uses]-> (NMEA)` — Cube Orange 与 Holybro Pixhawk 6X 通过 TELEM1 串口接收外置 GPS 的 NMEA 协议数据。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.2311s` | HTTP `2` | Tokens `3936`
- 实体对齐（relaxed）：S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), SpeedyBee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：SpeedyBee F405 Wing Mini 在 ArduPlane 下 S1/S2 副翼正常，但 S3 及之后舵机输出无信号，信号脚电压接近 0V。
  - [未匹配] `(SpeedyBee F405 Wing 非 mini 版固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：使用 SpeedyBee F405 Wing（非 mini）对应固件可修复 F405 Wing Mini 的 S3-S9 舵机无输出问题。
- **未命中 Gold 核心三元组**：
  - `r2`: `(刷写 SpeedyBee F405 Wing 对应固件) -[mitigates]-> (S3-S9 舵机通道无输出)` — 发帖人确认问题为错刷固件，为 SpeedyBee F405 Wing Mini 改刷非 mini 版的 SpeedyBee F405 Wing 固件后故障修复。
  - `r3`: `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (INAV)` — 发帖人实测刷写 INAV 固件时 SpeedyBee F405 Wing Mini 的 S1–S9 全部通道均可正常输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `defer` (`no_usable_information`) | 耗时 `3.627s` | HTTP `1` | Tokens `2034`
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。
  - `r2`: `(ArduPlane) -[supports]-> (FrSky F-Port)` — 发帖人及回帖开发者均确认在 ArduPlane（及 Matek H743）上可正常使用 FrSky F-Port 协议。
  - `r3`: `(ArduPlane) -[supports]-> (FrSky S-Port)` — 发帖人实测 ArduPlane 搭配 Matek H743 可使 FrSky S-Port 正常通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.4587s` | HTTP `2` | Tokens `4516`
- 实体对齐（relaxed）：GPS[component] ≈ GPS 模块[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(GPS) -[connected_to]-> (UART6)`：用户计划将额外 GPS 连接到 UART6，但桥接跳线后仍不工作。
  - [未匹配] `(GPS) -[connected_to]-> (UART3)`：用户已有 GPS 连接在 UART3 上，并希望增加第二个 GPS。
- **未命中 Gold 核心三元组**：
  - `r1`: `(SpeedyBee F405 Wing) -[reports_fault]-> (UART6 焊盘外接无输出/不工作)` — 用户在 SpeedyBee F405 Wing 顶部 UART6 焊盘连接第二路 GPS 时测不到 5V，且在短接 UART6 跳线后仍未正常工作。
  - `r2`: `(改动无线板背面 UART6 跳线切换串口) -[mitigates]-> (UART6 焊盘外接无输出/不工作)` — 回帖依据官方手册指出 TX6/RX6 默认由无线板占用，需调整无线板背面的 UART6 跳线才能将信号切至顶部焊盘。
  - `r3`: `(GPS 模块) -[connected_to]-> (SpeedyBee F405 Wing)` — SpeedyBee F405 Wing 配备专用 GPS 端口 TX3/RX3（已有 GPS 接入），用户还尝试将第二路 GPS 接至 UART6 焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.513s` | HTTP `2` | Tokens `4176`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(MAVSDK) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：用户使用MAVSDK Python API在OptiTrack动捕房间飞行时切换OFFBOARD模式被拒绝，报CRITICAL REJECT OFFBOARD并自动切回ALTCTL。
  - [未匹配] `(MAVSDK) -[uses]-> (VisionPositionEstimate)`：用户通过MAVSDK的mocap.set_vision_position_estimate()发送VisionPositionEstimate消息向PX4提供动捕位置估计。
  - [未匹配] `(MAVSDK) -[uses]-> (set_position_velocity_ned)`：用户通过MAVSDK的offboard.set_position_velocity_ned()以PositionNedYaw和VelocityNedYaw消息发送带前馈速度的航点。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (动捕环境下切换 OFFBOARD 模式被拒绝)` — 在 Optitrack 动捕房内以 >2Hz 发送位置与速度设定点后通过遥控器切入 OFFBOARD 模式时，PX4 报错 CRITICAL REJECT OFFBOARD 并自动退回 ALTCTL。
  - `r2`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 用户使用 MAVSDK Python 的 set_vision_position_estimate 与 set_position_velocity_ned 接口向 PX4 发送动捕定位与离线控制设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.0421s` | HTTP `2` | Tokens `3471`
- 实体对齐（relaxed）：QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), survey任务中应用变慢与视频卡顿[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (survey任务中应用变慢与视频卡顿)`：QGroundControl安卓版在Siyi MK15上执行survey航线时，飞行4-6分钟后应用变慢、视频流卡顿并逐渐恶化。
  - [未匹配] `(相机拍照地图标记) -[reports_fault]-> (survey任务中应用变慢与视频卡顿)`：用户排查发现survey任务中相机拍照在地图上生成的相机符号过多时，导致MK15上的应用变慢。
- **未命中 Gold 核心三元组**：
  - `r2`: `(SIYI MK15) -[uses]-> (QGroundControl)` — 用户在 SIYI MK15 遥控地面站端运行最新版 Android QGroundControl。
  - `r3`: `(QGroundControl) -[applied_to]-> (Cube Orange)` — SIYI MK15 上的 QGroundControl 用于控制搭载 ArduPilot 4.07 的 Cube Orange 飞控。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.7894s` | HTTP `2` | Tokens `4918`
- **未命中 Gold 核心三元组**：
  - `r1`: `(MPU9250) -[connected_to]-> (Pixhawk 4 (FMUv5))` — 在 PX4 FMUv5（Pixhawk 4）板级硬件上通过引出的外部 SPI5 EXTERNAL1 总线端口连接外置 MPU9250 IMU。
  - `r2`: `(PX4) -[supports]-> (在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU)` — PX4 固件支持在 boards/px4/fmu-v5/init/rc.board_sensors 与 multicopter.cmake 中配置并加载外置 MPU9250 SPI 驱动（-S 对应 SPI5 EXTERNAL1）。
  - `r3`: `(MPU9250) -[uses]-> (SPI)` — MPU9250 惯性测量传感器通过 SPI 总线协议与飞控通信。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.7304s` | HTTP `2` | Tokens `4128`
- 实体对齐（relaxed）：MAVSDK-Python[software] ≈ MAVSDK Python[software] (exact_or_compat_alias), 切换 Offboard 时位置突跳[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(Offboard 模式) -[reports_fault]-> (切换 Offboard 时位置突跳)`：使用 MAVSDK 在飞行中启用 offboard 模式并先发送 PositionNedYaw 设定点时，无人机出现数米侧向和下降的强烈突跳。
  - [未匹配] `(VelocityNedYaw) -[mitigates]-> (切换 Offboard 时位置突跳)`：将首个设定点改为 VelocityNedYaw(0,0,0,yaw) 后，飞行中切入 offboard 模式变得平滑，不再出现突跳。
  - [未匹配] `(MAVSDK-Python) -[uses]-> (Offboard 模式)`：主题使用 MAVSDK/Python 调用 offboard.set_position_ned 等接口在飞行中启动 offboard 模式。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 实机飞行中先发送 PositionNedYaw 再切入 PX4 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。
  - `r2`: `(切入前间隔发送两次零速度 VelocityNedYaw 设定点) -[mitigates]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 发帖人已采纳确认：改在切入前发送零速度设定点 VelocityNedYaw(0.0, 0.0, 0.0, yaw)，并间隔 1 秒连续调用两次可实现空中平滑切入 OFFBOARD。
  - `r3`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 使用 MAVSDK Python 异步接口向 PX4 发送 offboard 位置或速度设定点以执行空中模式切换。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.494s` | HTTP `2` | Tokens `3744`
- 实体对齐（relaxed）：新建Windows用户运行QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC启动失败无GUI[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC启动失败无GUI)`：QGroundControl在Windows 10更新后无法启动，后台进程占用约30% CPU且无GUI显示。
  - [命中 core `r2`] `(新建Windows用户运行QGC) -[mitigates]-> (QGC启动失败无GUI)`：用户通过创建第二个Windows用户账户运行QGC，绕过了启动失败问题。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.523s` | HTTP `2` | Tokens `6505`
- 程序实体拦截：`{"entity:atc_str_rat_ff": "程序拒绝：实体身份或命名不合法", "entity:psc_vel_ff": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：ArduPilot Rover[software] ≈ ArduRover[software] (substring_relaxed), Wobbly path（转向抖动/蛇形路径）[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduPilot Rover) -[reports_fault]-> (Wobbly path（转向抖动/蛇形路径）)`：慢速拖拉机在 ArduRover 下直线行驶时转向输出叠加高频噪声，形成轻微蛇形路径（wobbly path）。
- **未命中 Gold 核心三元组**：
  - `r2`: `(调高转向速率前馈 ATC_STR_RAT_FF 等控制参数) -[mitigates]-> (低速无人车直线循迹摆动与转向输出抖动)` — 发帖人已采纳实测确认：将转向速率前馈参数 ATC_STR_RAT_FF 从 0.7 提升至 2.8（并配合巡航速度与最大转向速率调整）显著提升直线走线稳定性并解决问题。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.3304s` | HTTP `2` | Tokens `6518`
- 实体对齐（relaxed）：PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[product] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna需改装线缆将pin-4与pin-5接地并互换SDA/SCL后接入PixHawk1的IIC接口。
- **未命中 Gold 核心三元组**：
  - `r3`: `(Benewake TF-Luna) -[uses]-> (I2C)` — Benewake TF-Luna 默认串口外可通过将 Pin5 接地切换至 I2C 总线通信（支持地址 0x08/0x09 级联）。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.0175s` | HTTP `2` | Tokens `8752`
- 实体对齐（relaxed）：u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias), GPS 无法锁定卫星[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS 无法锁定卫星)`：u-blox Neo-M8N 在 PX4 上 gps status 显示 fix_type 为 0、satellites_used 为 0，无法锁定卫星。
  - [未匹配] `(gps status) -[applied_to]-> (GPS 无法锁定卫星)`：通过 nsh 的 gps status 命令查看卫星数与 fix_type，用于排查 GPS 无法锁定的问题。
  - [未匹配] `(u-blox Neo-M8N) -[connected_to]-> (Pixhawk)`：GPS 模块通过串口连接至 Pixhawk，gps status 显示端口 /dev/ttyS0、波特率 115200 且状态 OK。
- **未命中 Gold 核心三元组**：
  - `r2`: `(移至开阔室外等待 GNSS 星历搜星初始化) -[mitigates]-> (GPS 通信正常但无法定位（satellites_used=0）)` — 已采纳回复指出设备通信已就绪只是室内或新地区搜星未完成，发帖人移至室外开阔空地等待 2–3 分钟后成功锁定 GPS。
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `12.7422s` | HTTP `2` | Tokens `6335`
- 实体对齐（relaxed）：Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), R-XSR[product] ≈ FrSky R-XSR[component] (exact_or_compat_alias), SPM4650[product] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(Pixhawk 4) -[compatible_with]-> (Spektrum DSM)`：PX4 文档说明所有 Spektrum DSM 接收机兼容，需连接到 Pixhawk 4 的 SPKT/DSM 输入端口。
  - [命中 acceptable `a2`] `(SPM4650) -[connected_to]-> (Pixhawk 4)`：用户计划将 SPM4650 的 S、+、- 分别接到 Pixhawk 4 DSM 端口的 2(SBUS 信号)、4(3.3V) 和 5(GND) 引脚。
  - [命中 core `r1`] `(R-XSR) -[connected_to]-> (Pixhawk 4)`：FrSky R-XSR 接收机通过 GND、+5V 和 SBUS_OUT 连接到 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 端口。
- **未命中 Gold 核心三元组**：
  - `r2`: `(FrSky R-XSR) -[supports]-> (SBUS)` — FrSky R-XSR 同时支持 S.Bus 与 CPPM 信号输出（蓝灯常亮为 SBUS 模式，出厂默认为 CPPM 模式）。
  - `r3`: `(PX4) -[compatible_with]-> (Spektrum SPM4650)` — PX4 官方文档及 Pixhawk 4 的 DSM/SBUS 接口支持兼容 Spektrum DSM/SPM4650 等接收机（Pin2 信号、Pin4 3.3V、Pin5 GND）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.7994s` | HTTP `1` | Tokens `1747`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `2.5432s` | HTTP `1` | Tokens `2196`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `5.6187s` | HTTP `1` | Tokens `1825`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `4.5118s` | HTTP `1` | Tokens `1874`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0006s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0002s` | HTTP `0` | Tokens `0`
