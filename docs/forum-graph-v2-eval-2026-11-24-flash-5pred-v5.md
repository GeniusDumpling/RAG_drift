# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T13:42:56.477449+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:c515f8c00cdf54aead3bbea2`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=33.7224s`
- **调用与 Token 消耗**：HTTP 调用 `32` 次（缓存复用 `0` 次），总 Token `86619` （prompt `75372` + completion `11247`）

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
| `strict` | 46.9% | 56.5% | 51.2% | 9/14 (64.3%) | 13 | 2 | 32 | 23 | 0 |
| `relaxed` | 68.8% | 82.6% | 75.0% | 12/14 (85.7%) | 19 | 3 | 32 | 23 | 0 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 7.7999s | 2 / 6097 | 2/3/3 (gold 2) | 2/3/3 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 9.0884s | 2 / 4447 | 1/1/3 (gold 2) | 1/1/3 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 8.3397s | 2 / 4488 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `extract` (OK) | 8.3625s | 2 / 4583 | 0/1/2 (gold 1) | 0/1/2 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 8.1625s | 2 / 5036 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 8.9417s | 2 / 4439 | 1/1/2 (gold 1) | 1/1/2 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 6.8417s | 2 / 3875 | 1/1/1 (gold 1) | 1/1/1 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 8.0055s | 2 / 5299 | 0/0/2 (gold 1) | 1/1/2 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 8.2455s | 2 / 4389 | 1/1/2 (gold 2) | 2/2/2 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 7.3663s | 2 / 4238 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 8.8304s | 2 / 7508 | 0/0/2 (gold 2) | 2/2/2 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 9.6591s | 2 / 7357 | 0/0/3 (gold 1) | 1/2/3 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 9.3375s | 2 / 9334 | 1/1/3 (gold 3) | 2/2/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 10.1989s | 2 / 6741 | 0/0/1 (gold 1) | 0/0/1 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.9331s | 1 / 2053 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.0498s | 1 / 2470 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.8268s | 1 / 2104 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.7668s | 1 / 2161 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0003s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.7999s` | HTTP `2` | Tokens `6097`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), Mission Planner[software] ≈ Mission Planner[software] (exact_or_compat_alias), param_set 消息未送达飞控[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict), 设置 target_system 为正确系统 ID[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(MAVLink) -[reports_fault]-> (param_set 消息未送达飞控)`：通过 MAVLink 发送 param_set 设置 RTL_ALT 时消息未生效，原因是 target_system 为 0。
  - [命中 core `r2`] `(设置 target_system 为正确系统 ID) -[mitigates]-> (param_set 消息未送达飞控)`：回复指出 target_system 为 0 是问题所在，需按 MAVLink ID 分配规则设置正确的目标系统 ID。
  - [命中 acceptable `a1`] `(Mission Planner) -[compatible_with]-> (MAVLink)`：Mission Planner 中显示的参数名（如 RTL_ALT）即 MAVLink param_id，可直接用于 param_set 消息。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0884s` | HTTP `2` | Tokens `4447`
- 实体对齐（relaxed）：启用DTM/HDT等NMEA语句[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), GPS信号反复断连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(NMEA GPS) -[reports_fault]-> (GPS信号反复断连)`：外部NMEA GPS经RS232转UART接入Cube Orange或Pixhawk 6X后，GPSSTATE=3仅维持1-2秒便反复丢失并重连。
  - [未匹配] `(NMEA GPS) -[compatible_with]-> (ArduCopter)`：外部GPS以NMEA协议输出，经转换后接入ArduCopter飞控的TELEM1串口使用。
  - [命中 core `r2`] `(启用DTM/HDT等NMEA语句) -[mitigates]-> (GPS信号反复断连)`：仅发送1Hz/5Hz GGA数据流不足，需额外启用DTM、HDT等NMEA语句后断连问题解决。
- **未命中 Gold 核心三元组**：
  - `r1`: `(NMEA GPS) -[reports_fault]-> (NMEA GPS 通信反复断开重连)` — NMEA GPS 经 RS232 转 UART 接至 TELEM1 仅输出 1Hz/5Hz GGA 语句时，在 Cube Orange 与 Holybro Pixhawk 6X 上每隔数秒反复断连重连。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.3397s` | HTTP `2` | Tokens `4488`
- 实体对齐（relaxed）：刷写非 mini 版 F405 Wing 固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), Speedybee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedybee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：Speedybee F405 Wing Mini 在 ArduPlane 下 S1/S2 舵机正常，但 S3 及之后输出无信号、电压接近 0V。
  - [命中 core `r2`] `(刷写非 mini 版 F405 Wing 固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：用户确认故障原因是固件刷错，改用与 F405 Wing（非 mini）对应的正确固件后解决。
  - [未匹配] `(Speedybee F405 Wing Mini) -[compatible_with]-> (ArduPlane)`：该板需使用非 mini 版 F405 Wing 的 ArduPlane 固件，mini 名称对应的是另一块板。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.3625s` | HTTP `2` | Tokens `4583`
- 实体对齐（relaxed）：F-bus 与 Matek H743 通信失败[fault] ≈ FrSky F-Bus 通信无法建立[fault] (phrase_strict), FrSky F-port[protocol] ≈ FrSky F-Port[protocol] (exact_or_compat_alias), Matek H743[product] ≈ Matek H743[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(FrSky F-bus) -[reports_fault]-> (F-bus 与 Matek H743 通信失败)`：用户报告 FrSky F-bus 无法与 Matek H743 建立通信，而 F-port 和 S-port 可以正常通信。
  - [命中 acceptable `a1`] `(FrSky F-port) -[compatible_with]-> (Matek H743)`：用户实测 F-port 和 S-port 可与 Matek H743 正常通信。
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.1625s` | HTTP `2` | Tokens `5036`
- 实体对齐（relaxed）：Speedy Bee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), UART6 跳线[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict), UART6 焊盘无 5V/TX/RX 信号[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedy Bee F405 Wing) -[reports_fault]-> (UART6 焊盘无 5V/TX/RX 信号)`：用户报告 Speedy Bee F405 Wing 顶部 UART6 焊盘缺少 5V 且不确定 TX6/RX6 是否可用。
  - [命中 core `r2`] `(UART6 跳线) -[mitigates]-> (UART6 焊盘无 5V/TX/RX 信号)`：回复指出需移动无线板背面的 UART6 跳线，才能将 TX6/RX6 引到顶部焊盘自行使用。
  - [未匹配] `(GPS) -[connected_to]-> (Speedy Bee F405 Wing)`：用户表示 GPS 已接在 UART3 上，并希望再增加一个 GPS。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.9417s` | HTTP `2` | Tokens `4439`
- 实体对齐（relaxed）：OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：在Optitrack动捕房间内通过MAVSDK发送视觉位置估计与位置/速度设定点后，PX4拒绝切换OFFBOARD并自动切回ALTCTL。
  - [未匹配] `(MAVSDK) -[applied_to]-> (PX4)`：使用MAVSDK Python API向PX4发送视觉位置估计和位置/速度设定点以尝试进入OFFBOARD模式。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `6.8417s` | HTTP `2` | Tokens `3875`
- 实体对齐（relaxed）：相机拍照标记过多导致QGC变慢[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (相机拍照标记过多导致QGC变慢)`：QGC安卓版在survey任务中相机拍照生成大量地图标记后应用变慢、视频流卡顿。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.0055s` | HTTP `2` | Tokens `5299`
- 程序实体拦截：`{"entity:spi5_external1": "程序拒绝：实体身份或命名不合法", "entity:rc_board_sensors": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：PX4[software] ≈ PX4[software] (exact_or_compat_alias), SPI传感器启动命令配置[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_relaxed_single)
- **模型输出三元组**：
  - [未匹配] `(MPU9250) -[connected_to]-> (PX4 FMU-V5)`：MPU9250作为外部SPI传感器接入PX4 FMU-V5飞控。
  - [命中 core `r2`] `(SPI传感器启动命令配置) -[applied_to]-> (PX4)`：通过在rc.board_sensors中添加mpu9250启动命令并加载驱动来启用新SPI传感器。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.2455s` | HTTP `2` | Tokens `4389`
- 实体对齐（relaxed）：MAVSDK[software] ≈ MAVSDK Python[software] (substring_relaxed), 切入Offboard模式时无人机侧向/下坠偏移[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), VelocityNedYaw 速度设定点[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(MAVSDK) -[reports_fault]-> (切入Offboard模式时无人机侧向/下坠偏移)`：使用 MAVSDK/Python 在飞行中启用 offboard 模式时，无人机出现数米侧向和向下剧烈移动。
  - [命中 core `r2`] `(VelocityNedYaw 速度设定点) -[mitigates]-> (切入Offboard模式时无人机侧向/下坠偏移)`：将首个设定点改为 VelocityNedYaw(0,0,0,yaw) 后，飞行中切入 offboard 模式变得平滑。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.3663s` | HTTP `2` | Tokens `4238`
- 程序实体拦截：`{"entity:qt5sql_dll": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：新建 Windows 用户账户运行 QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC 启动失败（后台进程无 GUI）[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC 启动失败（后台进程无 GUI）)`：QGC 在 Windows 10 更新后无法启动，仅后台进程运行并占用约 30% CPU，无 GUI 且重复启动报已有实例。
  - [命中 core `r2`] `(新建 Windows 用户账户运行 QGC) -[mitigates]-> (QGC 启动失败（后台进程无 GUI）)`：用户通过在同一 PC 上新建第二个用户账户运行 QGC，成功规避启动失败问题。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.8304s` | HTTP `2` | Tokens `7508`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 调整转向率前馈与速度参数[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), wobbly path 转向抖动[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_relaxed_single)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (wobbly path 转向抖动)`：ArduRover 在极慢速拖拉机直线行驶时出现转向输出叠加噪声的 wobbly path 抖动。
  - [命中 core `r2`] `(调整转向率前馈与速度参数) -[mitigates]-> (wobbly path 转向抖动)`：将 ATC_STR_RAT_FF 从0.7调至2.8并配合调整 PSC_VEL_FF、CRUISE_SPEED、WP_SPEED、ATC_STR_RAT_MAX 等参数可显著改善直线行驶抖动。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.6591s` | HTTP `2` | Tokens `7357`
- 实体对齐（relaxed）：PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 acceptable `a1`] `(TF-Luna) -[compatible_with]-> (PixHawk1)`：TF-Luna 可通过 IIC 接口与 PixHawk1 飞控连接，用于避障和高度保持。
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna 接入 PixHawk1 的 IIC 接口时需将 pin-4 和 pin-5 接地，并互换 SDA/SCL 线序。
  - [未匹配] `(IIC 模式线缆改造与参数配置) -[mitigates]-> (Bad LiDAR Health)`：出现 Bad LiDAR Health 或 Bad Proximity 时，应检查 IIC 接线改造与供电是否正常，并按参数配置写入。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.3375s` | HTTP `2` | Tokens `9334`
- 实体对齐（relaxed）：GPS 无定位（satellites_used: 0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 室外开阔处等待 2-3 分钟获取 GNSS 定位[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(u-blox Neo-M8N) -[connected_to]-> (Pixhawk)`：u-blox Neo-M8N GPS 模块通过串口连接至 Pixhawk 飞控，gps status 显示端口 /dev/ttyS0、波特率 115200、协议 UBX 且状态 OK。
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS 无定位（satellites_used: 0）)`：gps status 输出显示 fix_type: 0、satellites_used: 0、hdop/vdop 为 99.99，表明 GNSS 设备工作但未锁定任何卫星。
  - [命中 core `r2`] `(室外开阔处等待 2-3 分钟获取 GNSS 定位) -[mitigates]-> (GPS 无定位（satellites_used: 0）)`：在室外开阔处等待两到三分钟让 GNSS 设备完成初始化并锁定卫星，最终解决了无定位问题。
- **未命中 Gold 核心三元组**：
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.1989s` | HTTP `2` | Tokens `6741`
- 程序实体拦截：`{"entity:spkt_dsm_port": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：FrSky R-XSR[product] ≈ FrSky R-XSR[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(FrSky R-XSR) -[compatible_with]-> (SBUS)`：R-XSR 支持 SBUS 与 CPPM 输出，默认 CPPM，可通过蓝灯状态确认并切换为 SBUS 模式。
- **未命中 Gold 核心三元组**：
  - `r1`: `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)` — 回帖明确指出应将 FrSky R-XSR 的 GND、+5V 与 SBUS_OUT（而非 SBUS_IN）接至 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 接口（S-Port 仅在需遥测时使用）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.9331s` | HTTP `1` | Tokens `2053`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.0498s` | HTTP `1` | Tokens `2470`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.8268s` | HTTP `1` | Tokens `2104`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.7668s` | HTTP `1` | Tokens `2161`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0003s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
