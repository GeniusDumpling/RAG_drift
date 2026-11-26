# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T06:32:42.989257+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:357ba8188256cdd04f3ab7f6`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=34.8078s`
- **调用与 Token 消耗**：HTTP 调用 `32` 次（缓存复用 `0` 次），总 Token `88103` （prompt `76466` + completion `11637`）

## 二、核心指标汇总

### 1. 门控分类（extract / skip / defer）

- **整体准确率**：**20 / 20 (100.0%)**
- **超长预筛检查（`FGV2-019 topic_too_long` 零调用拦截）**：`True`

| Gold / Pred | extract | skip | defer | failed |
|---|---:|---:|---:|---:|
| **extract** | 14 | 0 | 0 | 0 |
| **skip** | 0 | 4 | 0 | 0 |
| **defer** | 0 | 0 | 2 | 0 |

| 类别 | Precision | Recall | F1 |
|---|---:|---:|---:|
| `extract` | 100.0% | 100.0% | 100.0% |
| `skip` | 100.0% | 100.0% | 100.0% |
| `defer` | 100.0% | 100.0% | 100.0% |

### 2. 三元组抽取质量（Strict vs Relaxed 对齐）

| 评估模式 | Valid Precision | Core Recall | F1 | Topic Core Hit Rate | TP(core) | TP(acc) | Pred Total | Gold Core | 实体对命中但谓词不同 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `strict` | 36.1% | 32.4% | 34.2% | 9/14 (64.3%) | 12 | 1 | 36 | 37 | 2 |
| `relaxed` | 50.0% | 46.0% | 47.9% | 11/14 (78.6%) | 17 | 1 | 36 | 37 | 3 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 7.2338s | 2 / 5906 | 0/1/2 (gold 2) | 0/1/2 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 8.8664s | 2 / 4516 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 9.0853s | 2 / 4559 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `extract` (OK) | 8.9107s | 2 / 4653 | 1/1/2 (gold 3) | 1/1/2 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 7.5063s | 2 / 5084 | 2/2/2 (gold 3) | 2/2/2 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 7.8667s | 2 / 4476 | 1/1/2 (gold 2) | 1/1/2 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 7.5156s | 2 / 3999 | 1/1/2 (gold 3) | 1/1/2 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 8.9914s | 2 / 5650 | 0/0/2 (gold 3) | 0/0/2 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 8.5102s | 2 / 4560 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 7.4952s | 2 / 4400 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 8.92s | 2 / 7475 | 0/0/3 (gold 2) | 2/2/3 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 8.8965s | 2 / 7285 | 0/0/3 (gold 2) | 2/2/3 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 9.362s | 2 / 9369 | 1/1/3 (gold 3) | 2/2/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 10.7904s | 2 / 7001 | 0/0/3 (gold 3) | 0/0/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.4874s | 1 / 2125 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.0903s | 1 / 2587 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.8055s | 1 / 2203 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.7349s | 1 / 2255 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0003s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.2338s` | HTTP `2` | Tokens `5906`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), Mission Planner[software] ≈ Mission Planner[software] (exact_or_compat_alias), PARAM_SET 参数设置方法[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 acceptable `a1`] `(Mission Planner) -[uses]-> (MAVLink)`：Mission Planner 通过 MAVLink 显示并设置飞控参数。
  - [未匹配] `(PARAM_SET 参数设置方法) -[applied_to]-> (MAVLink)`：通过 MAVLink 的 PARAM_SET 消息以参数名 param_id 和值设置 RTL_ALT。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MAVLink) -[reports_fault]-> (MAVLink 参数设置未生效)` — 用户在 Java 中通过 MAVLink msg_param_set 发送 RTL_ALT 字节设置参数时未生效（且 target_system 为 0）。
  - `r2`: `(以参数名作为 param_id 并配置 target_system) -[mitigates]-> (MAVLink 参数设置未生效)` — 回帖说明 MAVLink PARAM_SET 无需数字序号而应传入参数名字符串作为 param_id，并需正确设置非零 target_system。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.8664s` | HTTP `2` | Tokens `4516`
- 实体对齐（relaxed）：启用DTM/HDT等必要NMEA语句[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), GPS信号反复断连重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict), NMEA[protocol] ≈ NMEA[protocol] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(ArduCopter) -[reports_fault]-> (GPS信号反复断连重连)`：ArduCopter在Cube Orange和Pixhawk 6X上均出现外部NMEA GPS信号数秒后丢失并反复重连、GPSSTATE短暂为3的现象。
  - [命中 core `r2`] `(启用DTM/HDT等必要NMEA语句) -[mitigates]-> (GPS信号反复断连重连)`：发帖者确认故障原因是GPS接收机仅发送GGA，需同时启用DTM、HDT等NMEA语句后问题解决。
  - [未匹配] `(NMEA) -[supports]-> (ArduCopter)`：外部GPS通过RS232转UART以NMEA协议接入ArduCopter飞控的TELEM1串口进行定位数据通信。
- **未命中 Gold 核心三元组**：
  - `r1`: `(外置 GPS 接收机) -[reports_fault]-> (NMEA GPS 通信反复断开重连)` — 外置 GPS 经 RS232 转 UART 接至 TELEM1 仅输出 1Hz/5Hz GGA 语句时，在 Cube Orange 与 Holybro Pixhawk 6X 上每隔数秒反复断连重连。
  - `r3`: `(Cube Orange) -[uses]-> (NMEA)` — Cube Orange 与 Holybro Pixhawk 6X 通过 TELEM1 串口接收外置 GPS 的 NMEA 协议数据。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0853s` | HTTP `2` | Tokens `4559`
- 实体对齐（relaxed）：刷写非 mini 版 F405 Wing 固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), SpeedyBee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：SpeedyBee F405 Wing Mini 在 ArduPlane 下 S1/S2 舵机正常，但 S3 至 S9 输出无信号、电压接近 0V。
  - [命中 core `r2`] `(刷写非 mini 版 F405 Wing 固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：用户确认故障源于刷错固件，改刷与 F405 Wing（非 mini）对应的正确固件后问题解决。
  - [未匹配] `(SpeedyBee F405 Wing Mini) -[uses]-> (ArduPlane)`：该飞控运行 ArduPlane 固件，S1/S2 舵机输出正常而其余输出通道无信号。
- **未命中 Gold 核心三元组**：
  - `r3`: `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (INAV)` — 发帖人实测刷写 INAV 固件时 SpeedyBee F405 Wing Mini 的 S1–S9 全部通道均可正常输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.9107s` | HTTP `2` | Tokens `4653`
- 实体对齐（relaxed）：ArduPlane[software] ≈ ArduPlane[software] (exact_or_compat_alias), FrSky F-bus 与 Matek H743 无法通信[fault] ≈ FrSky F-Bus 通信无法建立[fault] (phrase_strict), FrSky F-port[protocol] ≈ FrSky F-Port[protocol] (exact_or_compat_alias), Matek H743[product] ≈ Matek H743[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(Matek H743) -[reports_fault]-> (FrSky F-bus 与 Matek H743 无法通信)`：用户报告 Matek H743 无法与 FrSky F-bus 通信，而 F-port 和 S-port 可以通信。
  - [未匹配] `(ArduPlane) -[compatible_with]-> (FrSky F-port)`：用户表示在 ArduPlane 平台上 F-port 和 S-port 可以正常通信。
- **未命中 Gold 核心三元组**：
  - `r2`: `(ArduPlane) -[supports]-> (FrSky F-Port)` — 发帖人及回帖开发者均确认在 ArduPlane（及 Matek H743）上可正常使用 FrSky F-Port 协议。
  - `r3`: `(ArduPlane) -[supports]-> (FrSky S-Port)` — 发帖人实测 ArduPlane 搭配 Matek H743 可使 FrSky S-Port 正常通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.5063s` | HTTP `2` | Tokens `5084`
- 实体对齐（relaxed）：Speedy Bee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), UART6 跳线切换[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict), UART6 焊盘无 5V 及 TX6/RX6 信号[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedy Bee F405 Wing) -[reports_fault]-> (UART6 焊盘无 5V 及 TX6/RX6 信号)`：用户反映 Speedy Bee F405 Wing 顶部 UART6 焊盘没有 5V，且不确定 TX6/RX6 是否可用。
  - [命中 core `r2`] `(UART6 跳线切换) -[mitigates]-> (UART6 焊盘无 5V 及 TX6/RX6 信号)`：回复指出 TX6/RX6 默认被无线板占用，需移动无线板背面的 UART6 跳线才能使用顶部焊盘。
- **未命中 Gold 核心三元组**：
  - `r3`: `(GPS 模块) -[connected_to]-> (SpeedyBee F405 Wing)` — SpeedyBee F405 Wing 配备专用 GPS 端口 TX3/RX3（已有 GPS 接入），用户还尝试将第二路 GPS 接至 UART6 焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.8667s` | HTTP `2` | Tokens `4476`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：PX4在收到MAVSDK发送的视觉位置估计与位置/速度设定点后，切换OFFBOARD模式时返回CRITICAL REJECT OFFBOARD并自动回退ALTCTL。
  - [未匹配] `(MAVSDK) -[uses]-> (视觉位置估计)`：MAVSDK Python API通过mocap.set_vision_position_estimate()发送VisionPositionEstimate消息向PX4提供动捕位置。
- **未命中 Gold 核心三元组**：
  - `r2`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 用户使用 MAVSDK Python 的 set_vision_position_estimate 与 set_position_velocity_ned 接口向 PX4 发送动捕定位与离线控制设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.5156s` | HTTP `2` | Tokens `3999`
- 实体对齐（relaxed）：测绘任务相机图标过多导致QGC变慢[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (测绘任务相机图标过多导致QGC变慢)`：QGC Android 版在测绘任务中随相机拍照图标增多而变慢、视频流卡顿。
  - [未匹配] `(关闭地图相机拍照图标显示) -[mitigates]-> (测绘任务相机图标过多导致QGC变慢)`：用户提出通过移除地图上的相机拍照符号来避免图标累积导致的应用变慢。
- **未命中 Gold 核心三元组**：
  - `r2`: `(SIYI MK15) -[uses]-> (QGroundControl)` — 用户在 SIYI MK15 遥控地面站端运行最新版 Android QGroundControl。
  - `r3`: `(QGroundControl) -[applied_to]-> (Cube Orange)` — SIYI MK15 上的 QGroundControl 用于控制搭载 ArduPilot 4.07 的 Cube Orange 飞控。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.9914s` | HTTP `2` | Tokens `5650`
- 实体对齐（relaxed）：在 rc.board_sensors 添加启动命令并编译驱动[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict), MPU9250[component] ≈ MPU9250[component] (exact_or_compat_alias), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(PX4) -[uses]-> (MPU9250)`：PX4 已内置 mpu9250 驱动，可通过在 rc.board_sensors 添加启动命令并编译驱动来启用该传感器。
  - [未匹配] `(在 rc.board_sensors 添加启动命令并编译驱动) -[applied_to]-> (PX4)`：通过向 rc.board_sensors 添加启动命令并在 multicopter.cmake 的 DRIVERS 段加入驱动，将新 SPI 传感器接入 PX4。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MPU9250) -[connected_to]-> (Pixhawk 4 (FMUv5))` — 在 PX4 FMUv5（Pixhawk 4）板级硬件上通过引出的外部 SPI5 EXTERNAL1 总线端口连接外置 MPU9250 IMU。
  - `r2`: `(PX4) -[supports]-> (在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU)` — PX4 固件支持在 boards/px4/fmu-v5/init/rc.board_sensors 与 multicopter.cmake 中配置并加载外置 MPU9250 SPI 驱动（-S 对应 SPI5 EXTERNAL1）。
  - `r3`: `(MPU9250) -[uses]-> (SPI)` — MPU9250 惯性测量传感器通过 SPI 总线协议与飞控通信。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.5102s` | HTTP `2` | Tokens `4560`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), 切入 Offboard 时位置突跳[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), VelocityNedYaw 设定点[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(MAVSDK) -[reports_fault]-> (切入 Offboard 时位置突跳)`：使用 MAVSDK/Python 在飞行中启用 offboard 模式时，无人机出现数米侧向和下降的强烈突跳。
  - [命中 core `r2`] `(VelocityNedYaw 设定点) -[mitigates]-> (切入 Offboard 时位置突跳)`：将首个设定点改为 VelocityNedYaw(0,0,0,yaw) 后，飞行中切入 offboard 模式过渡平滑。
  - [未匹配] `(VelocityNedYaw 设定点) -[applied_to]-> (Offboard 模式)`：在启用 offboard 模式前先发送零速度 VelocityNedYaw 设定点，作为平滑切入的初始化步骤。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 实机飞行中先发送 PositionNedYaw 再切入 PX4 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。
  - `r3`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 使用 MAVSDK Python 异步接口向 PX4 发送 offboard 位置或速度设定点以执行空中模式切换。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.4952s` | HTTP `2` | Tokens `4400`
- 实体对齐（relaxed）：创建新Windows用户运行QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGC启动后无GUI且后台进程占用CPU[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC启动后无GUI且后台进程占用CPU)`：QGroundControl在Windows 10更新后启动时无GUI，仅后台进程运行并占用约30% CPU，再次打开提示已有实例运行。
  - [未匹配] `(QGroundControl) -[uses]-> (Qt5Sql.dll)`：事件查看器显示QGC故障模块为Qt5Sql.dll，表明QGC依赖Qt SQL模块。
  - [命中 core `r2`] `(创建新Windows用户运行QGC) -[mitigates]-> (QGC启动后无GUI且后台进程占用CPU)`：用户通过创建第二个Windows用户账户运行QGC，作为绕过启动故障的变通方案。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.92s` | HTTP `2` | Tokens `7475`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 提高位置控制器速度前馈（PSC_VEL_FF）[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), 直线行驶摆动（wobbly path）[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_relaxed_single)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (直线行驶摆动（wobbly path）)`：ArduRover 在极慢速拖拉机直线行驶时出现小幅路径摆动（wobbly path），表现为转向输出叠加高频噪声。
  - [未匹配] `(提高转向速率前馈增益（ATC_STR_RAT_FF）) -[mitigates]-> (直线行驶摆动（wobbly path）)`：将 ATC_STR_RAT_FF 从 0.7 提高到 2.8 后，直线行驶精度显著提升，摆动问题解决。
  - [命中 core `r2`] `(提高位置控制器速度前馈（PSC_VEL_FF）) -[mitigates]-> (直线行驶摆动（wobbly path）)`：开发者建议将 PSC_VEL_FF 设为 0.5 以缓解慢速车辆的路径摆动，但后续未明确实测确认。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.8965s` | HTTP `2` | Tokens `7285`
- 实体对齐（relaxed）：IIC[protocol] ≈ I2C[protocol] (exact_or_compat_alias), IIC模式接线改造与地址配置[method] ≈ 配置 ArduPilot AVOID 与 RNGFND1 参数接入 TF-Luna[method] (phrase_strict), PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna需将pin-4与pin-5同时接地并交换SDA/SCL线序后接入PixHawk1的IIC接口。
  - [命中 core `r3`] `(TF-Luna) -[uses]-> (IIC)`：TF-Luna默认通信为UART，通过接地pin-5并改造线缆可切换为IIC通信。
  - [未匹配] `(IIC模式接线改造与地址配置) -[mitigates]-> (Bad LiDAR Health)`：出现Bad LiDAR Health或Bad Proximity错误时，应检查IIC接线是否正确及供电是否正常。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.362s` | HTTP `2` | Tokens `9369`
- 实体对齐（relaxed）：GPS 无定位（satellites_used=0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 室外开阔处等待 GNSS 初始化[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias), u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS 无定位（satellites_used=0）)`：gps status 显示协议 UBX、状态 OK，但 fix_type 为 0、satellites_used 为 0、hdop 99.99，表明 GPS 模块通信正常却未搜到卫星。
  - [未匹配] `(u-blox Neo-M8N) -[uses]-> (PX4)`：Neo-M8N 通过串口以 UBX 协议向 PX4 提供 sensor_gps 数据，nsh 中 gps status 可读取其状态。
  - [命中 core `r2`] `(室外开阔处等待 GNSS 初始化) -[mitigates]-> (GPS 无定位（satellites_used=0）)`：在室外开阔处等待 2-3 分钟让 GNSS 完成初始化后，卫星数上升并成功定位，问题解决。
- **未命中 Gold 核心三元组**：
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.7904s` | HTTP `2` | Tokens `7001`
- 实体对齐（relaxed）：Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), FrSky R-XSR[product] ≈ FrSky R-XSR[component] (exact_or_compat_alias), Spektrum SPM4650[product] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(Spektrum SPM4650) -[connected_to]-> (SPKT/DSM RC 端口)`：用户计划将 SPM4650 的 S 信号线接 Pixhawk 4 DSM/SBUS 端口第2脚，+接第4脚3.3V，-接第5脚GND。
  - [未匹配] `(FrSky R-XSR) -[connected_to]-> (SPKT/DSM RC 端口)`：FrSky R-XSR 使用 GND、+5V 和 SBUS_OUT 三线连接 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 端口。
  - [未匹配] `(接收机信号线接 DSM/SBUS 端口并共地供电) -[applied_to]-> (Pixhawk 4)`：通过将接收机信号线接入 Pixhawk 4 的 DSM/SBUS 端口并共用 GND/供电，实现 Spektrum 或 FrSky 接收机与飞控的 RC 连接。
- **未命中 Gold 核心三元组**：
  - `r1`: `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)` — 回帖明确指出应将 FrSky R-XSR 的 GND、+5V 与 SBUS_OUT（而非 SBUS_IN）接至 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 接口（S-Port 仅在需遥测时使用）。
  - `r2`: `(FrSky R-XSR) -[supports]-> (SBUS)` — FrSky R-XSR 同时支持 S.Bus 与 CPPM 信号输出（蓝灯常亮为 SBUS 模式，出厂默认为 CPPM 模式）。
  - `r3`: `(PX4) -[compatible_with]-> (Spektrum SPM4650)` — PX4 官方文档及 Pixhawk 4 的 DSM/SBUS 接口支持兼容 Spektrum DSM/SPM4650 等接收机（Pin2 信号、Pin4 3.3V、Pin5 GND）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.4874s` | HTTP `1` | Tokens `2125`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.0903s` | HTTP `1` | Tokens `2587`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.8055s` | HTTP `1` | Tokens `2203`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.7349s` | HTTP `1` | Tokens `2255`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0003s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
