# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T09:37:30.029771+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:b5d374421f3fe6da82c37e94`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=33.9484s`
- **调用与 Token 消耗**：HTTP 调用 `32` 次（缓存复用 `0` 次），总 Token `86654` （prompt `74483` + completion `12171`）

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
| `strict` | 61.1% | 48.6% | 54.2% | 13/14 (92.9%) | 18 | 4 | 36 | 37 | 0 |
| `relaxed` | 69.4% | 56.8% | 62.5% | 14/14 (100.0%) | 21 | 4 | 36 | 37 | 0 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 7.4116s | 2 / 6103 | 2/3/3 (gold 2) | 2/3/3 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 8.8597s | 2 / 4443 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 9.0698s | 2 / 4533 | 2/2/3 (gold 3) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `extract` (OK) | 7.8467s | 2 / 4525 | 1/2/2 (gold 3) | 1/2/2 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 8.7956s | 2 / 5150 | 2/3/3 (gold 3) | 2/3/3 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 8.3517s | 2 / 4393 | 1/1/3 (gold 2) | 1/1/3 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 7.3072s | 2 / 3820 | 1/1/1 (gold 3) | 1/1/1 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 8.6844s | 2 / 5426 | 1/1/1 (gold 3) | 1/1/1 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 8.6361s | 2 / 4415 | 1/1/3 (gold 3) | 1/1/3 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 7.0805s | 2 / 4134 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 9.3898s | 2 / 7453 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 11.0815s | 2 / 7504 | 0/0/3 (gold 2) | 1/1/3 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 10.0741s | 2 / 9396 | 1/1/3 (gold 3) | 3/3/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 9.1013s | 2 / 6741 | 1/2/3 (gold 3) | 1/2/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.7746s | 1 / 1986 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 1.8564s | 1 / 2440 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.9854s | 1 / 2062 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.718s | 1 / 2130 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0005s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.4116s` | HTTP `2` | Tokens `6103`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), Mission Planner[software] ≈ Mission Planner[software] (exact_or_compat_alias), MAVLink PARAM_SET 设置参数无效[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict), 设置 target_system 并正确填充 param_id 字节数组[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(MAVLink) -[reports_fault]-> (MAVLink PARAM_SET 设置参数无效)`：用户通过 Java 发送 MAVLink PARAM_SET 设置 RTL_ALT 时 param_id 字节数组已正确为 ASCII，但消息未生效。
  - [命中 acceptable `a1`] `(Mission Planner) -[compatible_with]-> (MAVLink)`：Mission Planner 可显示参数名与值，用户需通过 MAVLink 协议按参数名设置参数。
  - [命中 core `r2`] `(设置 target_system 并正确填充 param_id 字节数组) -[mitigates]-> (MAVLink PARAM_SET 设置参数无效)`：回复指出 target_system 为 0 是问题所在，需按 MAVLink ID 分配设置目标系统并正确填充 param_id。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.8597s` | HTTP `2` | Tokens `4443`
- 实体对齐（relaxed）：启用 DTM/HDT 等 NMEA 语句[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), NMEA GPS 反复断连故障[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict), NMEA GPS[protocol] ≈ NMEA[protocol] (substring_relaxed)
- **模型输出三元组**：
  - [未匹配] `(NMEA GPS) -[reports_fault]-> (NMEA GPS 反复断连故障)`：外部 NMEA GPS 经 RS232-UART 转换接入 TELEM1 后，在 Cube Orange 与 Pixhawk 6X 上均反复丢失并重连，GPSSTATE 仅短暂为 3。
  - [命中 core `r2`] `(启用 DTM/HDT 等 NMEA 语句) -[mitigates]-> (NMEA GPS 反复断连故障)`：发帖人确认故障原因是 GPS 源仅输出 GGA，需同时启用 DTM、HDT 等其他 NMEA 数据流后问题解决。
  - [未匹配] `(启用 DTM/HDT 等 NMEA 语句) -[applied_to]-> (NMEA GPS)`：该方法应用于 NMEA GPS 数据源配置，要求其输出除 GGA 外的 DTM、HDT 等语句。
- **未命中 Gold 核心三元组**：
  - `r1`: `(外置 GPS 接收机) -[reports_fault]-> (NMEA GPS 通信反复断开重连)` — 外置 GPS 经 RS232 转 UART 接至 TELEM1 仅输出 1Hz/5Hz GGA 语句时，在 Cube Orange 与 Holybro Pixhawk 6X 上每隔数秒反复断连重连。
  - `r3`: `(Cube Orange) -[compatible_with]-> (NMEA)` — Cube Orange 与 Holybro Pixhawk 6X 通过 TELEM1 串口接收外置 GPS 的 NMEA 协议数据。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0698s` | HTTP `2` | Tokens `4533`
- 实体对齐（relaxed）：刷写非 mini 版 F405 Wing 固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), SpeedyBee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：SpeedyBee F405 Wing Mini 在 ArduPlane 下 S1/S2 舵机正常，但 S3 及之后输出引脚电压接近 0V，舵机/电调无输出。
  - [命中 core `r2`] `(刷写非 mini 版 F405 Wing 固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：用户发现是固件刷错，改用与 SpeedyBee F405 Wing（非 mini）对应的固件后 S3-S9 输出恢复正常。
  - [未匹配] `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (ArduPlane)`：该板需使用非 mini 版 F405 Wing 的 ArduPlane 固件才能正常驱动 S3-S9 输出，刷 F405 Mini 固件则不兼容。
- **未命中 Gold 核心三元组**：
  - `r3`: `(SpeedyBee F405 Wing Mini) -[compatible_with]-> (INAV)` — 发帖人实测刷写 INAV 固件时 SpeedyBee F405 Wing Mini 的 S1–S9 全部通道均可正常输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.8467s` | HTTP `2` | Tokens `4525`
- 实体对齐（relaxed）：Matek H743 与 FrSky F-bus 通信失败[fault] ≈ FrSky F-Bus 通信无法建立[fault] (phrase_strict), FrSky F.Port[protocol] ≈ FrSky F-Port[protocol] (exact_or_compat_alias), Matek H743[product] ≈ Matek H743[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(Matek H743) -[reports_fault]-> (Matek H743 与 FrSky F-bus 通信失败)`：用户报告 Matek H743 无法与 FrSky F-bus 通信，而 F-port 和 S-port 可以正常通信。
  - [命中 acceptable `a1`] `(Matek H743) -[compatible_with]-> (FrSky F.Port)`：用户实测 Matek H743 可与 FrSky F.Port 通信，S.Port 也可通信。
- **未命中 Gold 核心三元组**：
  - `r2`: `(ArduPlane) -[compatible_with]-> (FrSky F-Port)` — 发帖人及回帖开发者均确认在 ArduPlane（及 Matek H743）上可正常使用 FrSky F-Port 协议。
  - `r3`: `(ArduPlane) -[compatible_with]-> (FrSky S-Port)` — 发帖人实测 ArduPlane 搭配 Matek H743 可使 FrSky S-Port 正常通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.7956s` | HTTP `2` | Tokens `5150`
- 程序实体拦截：`{"entity:uart6": "程序拒绝：实体身份或命名不合法", "entity:uart6_jumper": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：移动无线板背面 UART6 跳线[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict), SpeedyBee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), UART6 顶部焊盘无 5V 及 TX6/RX6 输出[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing) -[reports_fault]-> (UART6 顶部焊盘无 5V 及 TX6/RX6 输出)`：用户报告 SpeedyBee F405 Wing 顶部 UART6 焊盘没有 5V，且不确定 TX6/RX6 是否可用。
  - [命中 core `r2`] `(移动无线板背面 UART6 跳线) -[mitigates]-> (UART6 顶部焊盘无 5V 及 TX6/RX6 输出)`：回复指出 TX6/RX6 默认由无线板占用，需移动无线板背面的 UART6 跳线才能使用顶部焊盘连接。
  - [命中 acceptable `a1`] `(移动无线板背面 UART6 跳线) -[applied_to]-> (SpeedyBee F405 Wing)`：该跳线调整方法应用于 SpeedyBee F405 Wing 飞控以启用 UART6 顶部焊盘。
- **未命中 Gold 核心三元组**：
  - `r3`: `(GPS 模块) -[connected_to]-> (SpeedyBee F405 Wing)` — SpeedyBee F405 Wing 配备专用 GPS 端口 TX3/RX3（已有 GPS 接入），用户还尝试将第二路 GPS 接至 UART6 焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.3517s` | HTTP `2` | Tokens `4393`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), OptiTrack[product] ≈ Optitrack[product] (exact_or_compat_alias), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：在OptiTrack动捕室内通过MAVSDK发送视觉位置估计与位置/速度设定点后，PX4拒绝切换OFFBOARD模式并自动切回ALTCTL。
  - [未匹配] `(MAVSDK) -[applied_to]-> (视觉位置估计)`：使用MAVSDK Python API的set_vision_position_estimate()向PX4发送VisionPositionEstimate消息提供动捕位置。
  - [未匹配] `(OptiTrack) -[compatible_with]-> (视觉位置估计)`：OptiTrack动捕系统提供的位置数据被作为视觉位置估计输入PX4。
- **未命中 Gold 核心三元组**：
  - `r2`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 用户使用 MAVSDK Python 的 set_vision_position_estimate 与 set_position_velocity_ned 接口向 PX4 发送动捕定位与离线控制设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.3072s` | HTTP `2` | Tokens `3820`
- 实体对齐（relaxed）：QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC survey 任务中相机图标累积导致界面变慢[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC survey 任务中相机图标累积导致界面变慢)`：Android 版 QGroundControl 在 Siyi MK15 上执行 survey 航线约 4-6 分钟后变慢、视频流卡顿，手动飞行 30 分钟无此问题。
- **未命中 Gold 核心三元组**：
  - `r2`: `(SIYI MK15) -[compatible_with]-> (QGroundControl)` — 用户在 SIYI MK15 遥控地面站端运行最新版 Android QGroundControl。
  - `r3`: `(QGroundControl) -[applied_to]-> (Cube Orange)` — SIYI MK15 上的 QGroundControl 用于控制搭载 ArduPilot 4.07 的 Cube Orange 飞控。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.6844s` | HTTP `2` | Tokens `5426`
- 程序实体拦截：`{"entity:spi5_external1": "程序拒绝：实体身份或命名不合法", "entity:rc_board_sensors": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：PX4[software] ≈ PX4[software] (exact_or_compat_alias), 在 rc.board_sensors 中添加 SPI 传感器启动命令并加载驱动[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r2`] `(在 rc.board_sensors 中添加 SPI 传感器启动命令并加载驱动) -[applied_to]-> (PX4)`：通过在 rc.board_sensors 中添加 mpu9250 启动命令并在 multicopter.cmake 的 DRIVERS 段加入 imu/mpu9250 来加载驱动，使 PX4 识别外部 SPI 传感器。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MPU9250) -[connected_to]-> (Pixhawk 4 (FMUv5))` — 在 PX4 FMUv5（Pixhawk 4）板级硬件上通过引出的外部 SPI5 EXTERNAL1 总线端口连接外置 MPU9250 IMU。
  - `r3`: `(MPU9250) -[compatible_with]-> (SPI)` — MPU9250 惯性测量传感器通过 SPI 总线协议与飞控通信。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.6361s` | HTTP `2` | Tokens `4415`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), 切入 Offboard 时无人机突跳侧移下坠[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), VelocityNedYaw 设定点[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(MAVSDK) -[reports_fault]-> (切入 Offboard 时无人机突跳侧移下坠)`：使用 MAVSDK/Python 在飞行中启用 offboard 模式时，无人机以全速侧向移动数米并下坠。
  - [命中 core `r2`] `(VelocityNedYaw 设定点) -[mitigates]-> (切入 Offboard 时无人机突跳侧移下坠)`：改用 VelocityNedYaw(0,0,0,yaw) 作为首个设定点后，切入 offboard 模式变得平滑。
  - [未匹配] `(VelocityNedYaw 设定点) -[applied_to]-> (Offboard 模式)`：在启用 offboard 模式前先发送零速度 VelocityNedYaw 设定点，实现平滑过渡。
- **未命中 Gold 核心三元组**：
  - `r1`: `(PX4) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 实机飞行中先发送 PositionNedYaw 再切入 PX4 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。
  - `r3`: `(MAVSDK Python) -[applied_to]-> (PX4)` — 使用 MAVSDK Python 异步接口向 PX4 发送 offboard 位置或速度设定点以执行空中模式切换。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.0805s` | HTTP `2` | Tokens `4134`
- 程序实体拦截：`{"entity:qt5sqldll": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：新建 Windows 用户运行 QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC 启动失败（后台进程无 GUI）[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC 启动失败（后台进程无 GUI）)`：QGC 在 Windows 10 更新后无法启动，后台进程占用约 30% CPU 且无 GUI，再次启动报另一实例已运行。
  - [命中 core `r2`] `(新建 Windows 用户运行 QGC) -[mitigates]-> (QGC 启动失败（后台进程无 GUI）)`：用户通过创建第二个 Windows 用户账户运行 QGC 作为变通方案，可正常使用。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.3898s` | HTTP `2` | Tokens `7453`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 调整转向速率前馈增益[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), 慢速车辆转向抖动（wobbly path）[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (慢速车辆转向抖动（wobbly path）)`：用户报告 ArduRover 在极慢速拖拉机直线行驶时转向输出叠加高频噪声，形成轻微摆动路径。
  - [命中 core `r2`] `(调整转向速率前馈增益) -[mitigates]-> (慢速车辆转向抖动（wobbly path）)`：将 ATC_STR_RAT_FF 从 0.7 调至 2.8 后显著提升直线行驶精度，问题解决。
  - [未匹配] `(修正巡航速度与转向速率上限参数) -[mitigates]-> (慢速车辆转向抖动（wobbly path）)`：建议将 CRUISE_SPEED、WP_SPEED、ATC_STR_RAT_MAX、ATC_STR_ACC_MAX 调至车辆实际可达值以减少摆动。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.0815s` | HTTP `2` | Tokens `7504`
- 实体对齐（relaxed）：ArduPilot[software] ≈ ArduPilot[software] (exact_or_compat_alias), TF-Luna IIC 接线改造与 ArduPilot 参数配置[method] ≈ 配置 ArduPilot AVOID 与 RNGFND1 参数接入 TF-Luna[method] (phrase_strict), PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna 通过改造线缆将 pin-4 与 pin-5 接地后接入 PixHawk1 的 IIC 接口，SDA/SCL 需互换。
  - [未匹配] `(TF-Luna) -[compatible_with]-> (ArduPilot)`：TF-Luna 在 ArduPilot 中通过 RNGFNDx_TYPE=25 与 PRX_TYPE=4 等参数配置为 IIC 测距/避障传感器。
  - [未匹配] `(TF-Luna IIC 接线改造与 ArduPilot 参数配置) -[mitigates]-> (TF-Luna IIC 接入 PixHawk1 后无法工作)`：按文档改造 IIC 线缆、设置地址与 ArduPilot 参数可解决 TF-Luna 在 PixHawk1 上不工作的问题，但用户反馈仍需额外配置。
- **未命中 Gold 核心三元组**：
  - `r3`: `(Benewake TF-Luna) -[compatible_with]-> (I2C)` — Benewake TF-Luna 默认串口外可通过将 Pin5 接地切换至 I2C 总线通信（支持地址 0x08/0x09 级联）。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.0741s` | HTTP `2` | Tokens `9396`
- 实体对齐（relaxed）：GPS 无卫星锁定（satellites_used: 0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), u-blox Neo-M8N GPS[component] ≈ u-blox NEO-M8N[product] (substring_relaxed), 户外开阔处等待 GPS 初始化锁定[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N GPS) -[reports_fault]-> (GPS 无卫星锁定（satellites_used: 0）)`：u-blox Neo-M8N GPS 在 Pixhawk 上被识别且 UBX 协议通信正常，但 fix_type 为 0、satellites_used 为 0，无法锁定卫星。
  - [命中 core `r3`] `(u-blox Neo-M8N GPS) -[compatible_with]-> (PX4)`：gps status 显示 PX4 通过 UBX 协议在 /dev/ttyS0、115200 波特率下与 Neo-M8N 正常通信。
  - [命中 core `r2`] `(户外开阔处等待 GPS 初始化锁定) -[mitigates]-> (GPS 无卫星锁定（satellites_used: 0）)`：在户外开阔处等待两到三分钟让 GNSS 完成初始化后，卫星锁定问题得到解决。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.1013s` | HTTP `2` | Tokens `6741`
- 实体对齐（relaxed）：FrSky R-XSR[component] ≈ FrSky R-XSR[component] (exact_or_compat_alias), Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), Spektrum SPM4650[component] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 acceptable `a2`] `(Spektrum SPM4650) -[connected_to]-> (Pixhawk 4)`：用户计划将 SPM4650 的 S 接 Pixhawk 4 DSM/SBUS 端口第2脚信号、+ 接第4脚 3.3V、- 接第5脚 GND。
  - [命中 core `r1`] `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)`：FrSky R-XSR 只需 GND、+5V 和 SBUS_OUT 三线连接 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 端口。
  - [未匹配] `(R-XSR 切换 SBUS 模式) -[applied_to]-> (FrSky R-XSR)`：R-XSR 默认输出 CPPM，需按官方视频切换为 SBUS 模式（蓝灯常亮表示 SBUS）。
- **未命中 Gold 核心三元组**：
  - `r2`: `(FrSky R-XSR) -[compatible_with]-> (SBUS)` — FrSky R-XSR 同时支持 S.Bus 与 CPPM 信号输出（蓝灯常亮为 SBUS 模式，出厂默认为 CPPM 模式）。
  - `r3`: `(PX4) -[compatible_with]-> (Spektrum SPM4650)` — PX4 官方文档及 Pixhawk 4 的 DSM/SBUS 接口支持兼容 Spektrum DSM/SPM4650 等接收机（Pin2 信号、Pin4 3.3V、Pin5 GND）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.7746s` | HTTP `1` | Tokens `1986`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.8564s` | HTTP `1` | Tokens `2440`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.9854s` | HTTP `1` | Tokens `2062`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.718s` | HTTP `1` | Tokens `2130`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0005s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
