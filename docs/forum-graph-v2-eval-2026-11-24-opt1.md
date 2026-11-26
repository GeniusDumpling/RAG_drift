# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T06:12:38.020307+00:00`
- **模型与策略**：`deepseek-v4.1-flash-economy` / `forum-graph-v2:ba7e8ace615ec8b69ee59db9`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=42.0427s`
- **调用与 Token 消耗**：HTTP 调用 `31` 次（缓存复用 `0` 次），总 Token `86205` （prompt `74971` + completion `11234`）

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
| `strict` | 29.4% | 21.6% | 24.9% | 6/14 (42.9%) | 8 | 2 | 34 | 37 | 1 |
| `relaxed` | 47.1% | 37.8% | 41.9% | 9/14 (64.3%) | 14 | 2 | 34 | 37 | 1 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 10.1098s | 2 / 5993 | 0/1/2 (gold 2) | 0/1/2 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 10.5749s | 2 / 4499 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 10.7589s | 2 / 4625 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `defer` (MISMATCH) | 2.4812s | 1 / 2429 | 0/0/0 (gold 3) | 0/0/0 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 8.2389s | 2 / 4803 | 0/0/1 (gold 3) | 0/0/1 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 11.3019s | 2 / 4595 | 1/2/3 (gold 2) | 1/2/3 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 9.5247s | 2 / 4238 | 0/0/3 (gold 3) | 1/1/3 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 11.3882s | 2 / 5757 | 0/0/2 (gold 3) | 0/0/2 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 9.4487s | 2 / 4457 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 9.7132s | 2 / 4482 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 11.2451s | 2 / 7456 | 0/0/2 (gold 2) | 2/2/2 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 11.2905s | 2 / 7295 | 0/0/3 (gold 2) | 2/2/3 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 12.488s | 2 / 9436 | 1/1/3 (gold 3) | 2/2/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 12.1834s | 2 / 6946 | 0/0/3 (gold 3) | 0/0/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 2.0809s | 1 / 2129 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.8483s | 1 / 2597 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 2.3963s | 1 / 2212 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 2.3643s | 1 / 2256 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0003s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.1098s` | HTTP `2` | Tokens `5993`
- 程序实体拦截：`{"entity:param_set": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), Mission Planner[software] ≈ Mission Planner[software] (exact_or_compat_alias), 以参数名作为 param_id 并设置非零 target_system[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 acceptable `a1`] `(Mission Planner) -[uses]-> (MAVLink)`：Mission Planner 通过 MAVLink 显示与设置飞控参数。
  - [未匹配] `(以参数名作为 param_id 并设置非零 target_system) -[applied_to]-> (ArduPilot)`：通过正确填写 param_id 与 target_system 的 PARAM_SET 消息来修改 ArduPilot 参数 RTL_ALT。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MAVLink) -[reports_fault]-> (MAVLink 参数设置未生效)` — 用户在 Java 中通过 MAVLink msg_param_set 发送 RTL_ALT 字节设置参数时未生效（且 target_system 为 0）。
  - `r2`: `(以参数名作为 param_id 并配置 target_system) -[mitigates]-> (MAVLink 参数设置未生效)` — 回帖说明 MAVLink PARAM_SET 无需数字序号而应传入参数名字符串作为 param_id，并需正确设置非零 target_system。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.5749s` | HTTP `2` | Tokens `4499`
- 实体对齐（relaxed）：启用完整NMEA语句流[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), NMEA GPS[protocol] ≈ NMEA[protocol] (substring_relaxed), GPS反复断连重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(NMEA GPS) -[reports_fault]-> (GPS反复断连重连)`：外部NMEA GPS接入飞控后每隔数秒丢失并重连，GPSSTATE短暂为3后再次断开。
  - [命中 core `r2`] `(启用完整NMEA语句流) -[mitigates]-> (GPS反复断连重连)`：发帖者确认故障原因是GPS接收机未发送DTM、HDT等必要NMEA语句，启用更多数据流后解决。
  - [未匹配] `(NMEA GPS) -[uses]-> (ArduCopter)`：外部NMEA GPS通过RS232转UART接入运行ArduCopter的飞控进行定位数据通信。
- **未命中 Gold 核心三元组**：
  - `r1`: `(外置 GPS 接收机) -[reports_fault]-> (NMEA GPS 通信反复断开重连)` — 外置 GPS 经 RS232 转 UART 接至 TELEM1 仅输出 1Hz/5Hz GGA 语句时，在 Cube Orange 与 Holybro Pixhawk 6X 上每隔数秒反复断连重连。
  - `r3`: `(Cube Orange) -[uses]-> (NMEA)` — Cube Orange 与 Holybro Pixhawk 6X 通过 TELEM1 串口接收外置 GPS 的 NMEA 协议数据。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.7589s` | HTTP `2` | Tokens `4625`
- 实体对齐（relaxed）：刷写非 mini 版同名板固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), SpeedyBee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：SpeedyBee F405 Wing Mini 在 ArduPlane 下 S1/S2 舵机正常，但 S3 至 S9 输出无信号、电压近 0V。
  - [未匹配] `(SpeedyBee F405 Wing Mini) -[uses]-> (ArduPlane)`：该板在 ArduPlane 固件下出现 S3-S9 输出异常，而换用 INAV 后所有引脚正常。
  - [命中 core `r2`] `(刷写非 mini 版同名板固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：发帖人确认问题源于刷错固件，改用与同名非 mini 板对应的正确固件后解决。
- **未命中 Gold 核心三元组**：
  - `r3`: `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (INAV)` — 发帖人实测刷写 INAV 固件时 SpeedyBee F405 Wing Mini 的 S1–S9 全部通道均可正常输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `defer` (`no_usable_information`) | 耗时 `2.4812s` | HTTP `1` | Tokens `2429`
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。
  - `r2`: `(ArduPlane) -[supports]-> (FrSky F-Port)` — 发帖人及回帖开发者均确认在 ArduPlane（及 Matek H743）上可正常使用 FrSky F-Port 协议。
  - `r3`: `(ArduPlane) -[supports]-> (FrSky S-Port)` — 发帖人实测 ArduPlane 搭配 Matek H743 可使 FrSky S-Port 正常通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.2389s` | HTTP `2` | Tokens `4803`
- 实体对齐（relaxed）：Speedy Bee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(Speedy Bee F405 Wing) -[connected_to]-> (UART6)`：Speedy Bee F405 Wing 的 UART6 默认连接无线模块，顶部焊盘需移动跳线后才能自行使用 TX6/RX6。
- **未命中 Gold 核心三元组**：
  - `r1`: `(SpeedyBee F405 Wing) -[reports_fault]-> (UART6 焊盘外接无输出/不工作)` — 用户在 SpeedyBee F405 Wing 顶部 UART6 焊盘连接第二路 GPS 时测不到 5V，且在短接 UART6 跳线后仍未正常工作。
  - `r2`: `(改动无线板背面 UART6 跳线切换串口) -[mitigates]-> (UART6 焊盘外接无输出/不工作)` — 回帖依据官方手册指出 TX6/RX6 默认由无线板占用，需调整无线板背面的 UART6 跳线才能将信号切至顶部焊盘。
  - `r3`: `(GPS 模块) -[connected_to]-> (SpeedyBee F405 Wing)` — SpeedyBee F405 Wing 配备专用 GPS 端口 TX3/RX3（已有 GPS 接入），用户还尝试将第二路 GPS 接至 UART6 焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.3019s` | HTTP `2` | Tokens `4595`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), Optitrack[product] ≈ Optitrack[product] (exact_or_compat_alias), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：PX4在收到MAVSDK发送的视觉位置估计与位置/速度设定点后仍拒绝切换OFFBOARD并自动切回ALTCTL。
  - [未匹配] `(MAVSDK) -[uses]-> (视觉位置估计消息发送)`：用户通过MAVSDK Python API的set_vision_position_estimate发送VisionPositionEstimate消息向PX4提供动捕位置。
  - [命中 acceptable `a1`] `(Optitrack) -[compatible_with]-> (PX4)`：Optitrack动捕系统通过MAVSDK发送视觉位置估计为PX4提供外部定位。
- **未命中 Gold 核心三元组**：
  - `r2`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 用户使用 MAVSDK Python 的 set_vision_position_estimate 与 set_position_velocity_ned 接口向 PX4 发送动捕定位与离线控制设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.5247s` | HTTP `2` | Tokens `4238`
- 实体对齐（relaxed）：QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), Siyi MK15[product] ≈ SIYI MK15[product] (exact_or_compat_alias), 测绘航线中相机图标过多导致应用变慢[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_relaxed_single)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (测绘航线中相机图标过多导致应用变慢)`：QGC Android 版在 Siyi MK15 上执行测绘航线时，随相机拍照图标增多应用逐渐变慢、视频流卡顿。
  - [未匹配] `(关闭/移除地图相机拍照图标) -[mitigates]-> (测绘航线中相机图标过多导致应用变慢)`：发帖人提出移除地图上相机拍照生成的小相机符号以缓解应用变慢，但尚未确认可行。
  - [未匹配] `(QGroundControl) -[applied_to]-> (Siyi MK15)`：QGC Android 版运行在 Siyi MK15 遥控器上，手动飞行正常，测绘航线时出现性能下降。
- **未命中 Gold 核心三元组**：
  - `r2`: `(SIYI MK15) -[uses]-> (QGroundControl)` — 用户在 SIYI MK15 遥控地面站端运行最新版 Android QGroundControl。
  - `r3`: `(QGroundControl) -[applied_to]-> (Cube Orange)` — SIYI MK15 上的 QGroundControl 用于控制搭载 ArduPilot 4.07 的 Cube Orange 飞控。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.3882s` | HTTP `2` | Tokens `5757`
- 实体对齐（relaxed）：在 rc.board_sensors 中添加传感器启动命令并加载驱动[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict), MPU9250[component] ≈ MPU9250[component] (exact_or_compat_alias), PX4[software] ≈ PX4[software] (exact_or_compat_alias), PX4 FMU-V5[product] ≈ Pixhawk 4 (FMUv5)[product] (substring_relaxed)
- **模型输出三元组**：
  - [未匹配] `(PX4 FMU-V5) -[uses]-> (PX4)`：用户运行 PX4 固件的 fmu-v5 飞控，通过修改板级初始化文件来启用新 SPI 传感器。
  - [未匹配] `(在 rc.board_sensors 中添加传感器启动命令并加载驱动) -[applied_to]-> (MPU9250)`：通过在 rc.board_sensors 中添加 mpu9250 启动命令（-R 8 -S）并在 multicopter.cmake 的 DRIVERS 段加入驱动，使系统识别并启动外部 SPI 上的 MPU9250。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MPU9250) -[connected_to]-> (Pixhawk 4 (FMUv5))` — 在 PX4 FMUv5（Pixhawk 4）板级硬件上通过引出的外部 SPI5 EXTERNAL1 总线端口连接外置 MPU9250 IMU。
  - `r2`: `(PX4) -[supports]-> (在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU)` — PX4 固件支持在 boards/px4/fmu-v5/init/rc.board_sensors 与 multicopter.cmake 中配置并加载外置 MPU9250 SPI 驱动（-S 对应 SPI5 EXTERNAL1）。
  - `r3`: `(MPU9250) -[uses]-> (SPI)` — MPU9250 惯性测量传感器通过 SPI 总线协议与飞控通信。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.4487s` | HTTP `2` | Tokens `4457`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), 切入 Offboard 时位置设定点导致突动[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), 改用零速度设定点切入 Offboard[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(MAVSDK) -[reports_fault]-> (切入 Offboard 时位置设定点导致突动)`：使用 MAVSDK/Python 在飞行中先设置 PositionNedYaw 设定点再启用 offboard 模式时，无人机侧向和下降突动数米。
  - [命中 core `r2`] `(改用零速度设定点切入 Offboard) -[mitigates]-> (切入 Offboard 时位置设定点导致突动)`：改用 VelocityNedYaw(0.0, 0.0, 0.0, yaw) 作为切入 offboard 的设定点后，飞行中切换变得平滑。
  - [未匹配] `(改用零速度设定点切入 Offboard) -[applied_to]-> (Offboard 模式)`：该方法用于在飞行中平滑切入 offboard 模式。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 实机飞行中先发送 PositionNedYaw 再切入 PX4 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。
  - `r3`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 使用 MAVSDK Python 异步接口向 PX4 发送 offboard 位置或速度设定点以执行空中模式切换。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.7132s` | HTTP `2` | Tokens `4482`
- 实体对齐（relaxed）：新建Windows用户账户运行QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC启动无界面且后台进程占用CPU[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC启动无界面且后台进程占用CPU)`：QGroundControl在Windows 10上启动后无GUI，仅后台任务运行并占用约30% CPU，再次启动提示已有实例运行。
  - [未匹配] `(QGroundControl) -[reports_fault]-> (Qt5Sql.dll模块故障)`：事件查看器显示QGC启动故障的出错模块为Qt5Sql.dll。
  - [命中 core `r2`] `(新建Windows用户账户运行QGC) -[mitigates]-> (QGC启动无界面且后台进程占用CPU)`：发帖者通过在原PC上新建第二个用户账户并在该账户下运行QGC，作为规避启动故障的临时方案。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.2451s` | HTTP `2` | Tokens `7456`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 调整转向速率前馈增益[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), 直线行驶摆动（wobbly path）[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_relaxed_single)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (直线行驶摆动（wobbly path）)`：ArduRover 在极慢速拖拉机直线行驶时出现小幅路径摆动，RCOut 上叠加约 10-20 峰峰值的噪声分量。
  - [命中 core `r2`] `(调整转向速率前馈增益) -[mitigates]-> (直线行驶摆动（wobbly path）)`：将 ATC_STR_RAT_FF 从 0.7 调到 2.8 后直线行驶精度显著提升，问题得到解决。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.2905s` | HTTP `2` | Tokens `7295`
- 实体对齐（relaxed）：IIC[protocol] ≈ I2C[protocol] (exact_or_compat_alias), TF-Luna IIC 接线改造与地址/参数配置[method] ≈ 配置 ArduPilot AVOID 与 RNGFND1 参数接入 TF-Luna[method] (phrase_strict), PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna 需改造线缆将 pin-4 与 pin-5 接地后，通过 IIC 接口连接 PixHawk1，并注意 SDA/SCL 线序互换。
  - [命中 core `r3`] `(TF-Luna) -[uses]-> (IIC)`：TF-Luna 默认通信为 UART，通过接地 pin-5 可切换为 IIC 模式与飞控通信。
  - [未匹配] `(TF-Luna IIC 接线改造与地址/参数配置) -[mitigates]-> (Bad LiDAR Health)`：按文档改造 IIC 线缆并设置地址与测距参数后，可避免出现 Bad LiDAR Health 或 Bad Proximity 报错。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `12.488s` | HTTP `2` | Tokens `9436`
- 实体对齐（relaxed）：GPS 无定位（satellites_used=0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 室外等待 GNSS 初始化[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS 无定位（satellites_used=0）)`：gps status 显示 u-blox Neo-M8N 协议 UBX、状态 OK，但 fix_type 为 0、satellites_used 为 0，即设备通信正常却无法获得卫星定位。
  - [未匹配] `(u-blox Neo-M8N) -[connected_to]-> (Pixhawk)`：GPS 模块通过 TELEM1 串口连接到 Pixhawk，PX4 的 gps 驱动可正常读取其 UBX 数据。
  - [命中 core `r2`] `(室外等待 GNSS 初始化) -[mitigates]-> (GPS 无定位（satellites_used=0）)`：发帖者按建议在室外等待两到三分钟让 GNSS 完成初始化后，GPS 定位问题得到解决。
- **未命中 Gold 核心三元组**：
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `12.1834s` | HTTP `2` | Tokens `6946`
- 实体对齐（relaxed）：Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), FrSky R-XSR[component] ≈ FrSky R-XSR[component] (exact_or_compat_alias), Spektrum SPM4650[component] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(Spektrum SPM4650) -[connected_to]-> (DSM/SBUS RC 端口)`：SPM4650 的 S/+/- 分别接到 Pixhawk 4 DSM/SBUS RC 端口的 2(SBUS 信号)、4(VDD_3V3_SPEKTRUM) 和 5(GND)。
  - [未匹配] `(FrSky R-XSR) -[connected_to]-> (DSM/SBUS RC 端口)`：R-XSR 接收机使用 GND、+5V 和 SBUS_OUT 三根线连接到 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 端口。
  - [未匹配] `(SPKT/DSM 端口自定义接线) -[applied_to]-> (Pixhawk 4)`：通过将 5 针 JST-GH 转 4 针 JST-GH 自定义线接到 SPKT/DSM 端口，实现 Spektrum 接收机与 Pixhawk 4 的连接。
- **未命中 Gold 核心三元组**：
  - `r1`: `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)` — 回帖明确指出应将 FrSky R-XSR 的 GND、+5V 与 SBUS_OUT（而非 SBUS_IN）接至 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 接口（S-Port 仅在需遥测时使用）。
  - `r2`: `(FrSky R-XSR) -[supports]-> (SBUS)` — FrSky R-XSR 同时支持 S.Bus 与 CPPM 信号输出（蓝灯常亮为 SBUS 模式，出厂默认为 CPPM 模式）。
  - `r3`: `(PX4) -[compatible_with]-> (Spektrum SPM4650)` — PX4 官方文档及 Pixhawk 4 的 DSM/SBUS 接口支持兼容 Spektrum DSM/SPM4650 等接收机（Pin2 信号、Pin4 3.3V、Pin5 GND）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.0809s` | HTTP `1` | Tokens `2129`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.8483s` | HTTP `1` | Tokens `2597`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `2.3963s` | HTTP `1` | Tokens `2212`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.3643s` | HTTP `1` | Tokens `2256`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0003s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
