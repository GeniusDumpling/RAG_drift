# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T13:38:11.815216+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:1fd268a89780958b6dc0df35`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=32.1362s`
- **调用与 Token 消耗**：HTTP 调用 `32` 次（缓存复用 `0` 次），总 Token `78623` （prompt `69126` + completion `9497`）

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
| `strict` | 51.8% | 60.9% | 56.0% | 9/14 (64.3%) | 14 | 0 | 27 | 23 | 0 |
| `relaxed` | 63.0% | 73.9% | 68.0% | 10/14 (71.4%) | 17 | 0 | 27 | 23 | 0 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 7.1987s | 2 / 5622 | 1/1/2 (gold 2) | 2/2/2 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 7.0149s | 2 / 3867 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 6.6624s | 2 / 3927 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `extract` (OK) | 4.8318s | 2 / 3664 | 0/0/1 (gold 1) | 0/0/1 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 6.6817s | 2 / 4504 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 8.0496s | 2 / 4196 | 1/1/3 (gold 1) | 1/1/3 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 5.3705s | 2 / 3332 | 0/0/1 (gold 1) | 1/1/1 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 6.6122s | 2 / 4767 | 0/0/1 (gold 1) | 0/0/1 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 7.288s | 2 / 3913 | 1/1/2 (gold 2) | 1/1/2 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 7.6429s | 2 / 4192 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 8.4802s | 2 / 7156 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 7.4021s | 2 / 6620 | 0/0/2 (gold 1) | 0/0/2 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 7.9273s | 2 / 8628 | 1/1/2 (gold 3) | 2/2/2 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 12.0622s | 2 / 6324 | 0/0/1 (gold 1) | 0/0/1 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.4876s | 1 / 1821 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.0596s | 1 / 2266 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.445s | 1 / 1881 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.4905s | 1 / 1943 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0004s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.1987s` | HTTP `2` | Tokens `5622`
- 实体对齐（relaxed）：MAVLink PARAM_SET 消息[protocol] ≈ MAVLink[protocol] (substring_relaxed), PARAM_SET 设置参数无效[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict), 设置 target_system 字段[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(MAVLink PARAM_SET 消息) -[reports_fault]-> (PARAM_SET 设置参数无效)`：通过 MAVLink PARAM_SET 发送 RTL_ALT 参数时未生效，param_id 字节编码正确但 target_system 为 0。
  - [命中 core `r2`] `(设置 target_system 字段) -[mitigates]-> (PARAM_SET 设置参数无效)`：需正确填写 target_system（及 target_component）字段，否则 PARAM_SET 消息不会被飞控处理。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.0149s` | HTTP `2` | Tokens `3867`
- 实体对齐（relaxed）：启用DTM/HDT等额外NMEA语句[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), GPS信号反复断连重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict), NMEA GPS[protocol] ≈ NMEA GPS[protocol] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(NMEA GPS) -[reports_fault]-> (GPS信号反复断连重连)`：外部NMEA GPS经RS232转UART接入ArduCopter后，GPS状态反复丢失并重连，仅保持GPSSTATE=3约1-2秒。
  - [命中 core `r2`] `(启用DTM/HDT等额外NMEA语句) -[mitigates]-> (GPS信号反复断连重连)`：仅发送GGA 5Hz不足，需启用DTM、HDT等额外NMEA数据流后问题解决。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `6.6624s` | HTTP `2` | Tokens `3927`
- 实体对齐（relaxed）：刷非 mini 版 F405 Wing 固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), Speedybee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedybee F405 Wing Mini) -[reports_fault]-> (S3-S9 输出无信号)`：Speedybee F405 Wing Mini 在 ArduPlane 下 S3 至 S9 输出无信号，S1/S2 正常。
  - [命中 core `r2`] `(刷非 mini 版 F405 Wing 固件) -[mitigates]-> (S3-S9 输出无信号)`：改用非 mini 版 F405 Wing 的固件后 S3-S9 输出恢复正常。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `4.8318s` | HTTP `2` | Tokens `3664`
- 实体对齐（relaxed）：F-bus 无法与飞控通信[fault] ≈ FrSky F-Bus 通信无法建立[fault] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(FrSky F-bus) -[reports_fault]-> (F-bus 无法与飞控通信)`：FrSky F-bus 在 ArduPlane 与 Matek H743 上无法建立通信，而 F-port 和 S-port 可正常通信。
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `6.6817s` | HTTP `2` | Tokens `4504`
- 实体对齐（relaxed）：移动无线板背面 UART6 跳线[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict), SpeedyBee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), UART6 顶部焊盘无 5V 且 TX6/RX6 不可用[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(SpeedyBee F405 Wing) -[reports_fault]-> (UART6 顶部焊盘无 5V 且 TX6/RX6 不可用)`：SpeedyBee F405 Wing 顶部 UART6 焊盘缺少 5V，TX6/RX6 是否可用不明确。
  - [命中 core `r2`] `(移动无线板背面 UART6 跳线) -[mitigates]-> (UART6 顶部焊盘无 5V 且 TX6/RX6 不可用)`：移动无线板背面的 UART6 跳线后，顶部焊盘上的 TX6/RX6 可自行使用。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.0496s` | HTTP `2` | Tokens `4196`
- 实体对齐（relaxed）：OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：PX4在动捕房间中手动起飞后经RC切换OFFBOARD时返回CRITICAL REJECT OFFBOARD并自动切回ALTCTL。
  - [未匹配] `(set_vision_position_estimate) -[applied_to]-> (PX4)`：通过MAVSDK的set_vision_position_estimate以VisionPositionEstimate消息向PX4发送动捕位置估计。
  - [未匹配] `(set_position_velocity_ned) -[applied_to]-> (PX4)`：通过MAVSDK的set_position_velocity_ned以PositionNedYaw与VelocityNedYaw消息发送航点及前馈速度。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `5.3705s` | HTTP `2` | Tokens `3332`
- 实体对齐（relaxed）：QGroundControl Android版[software] ≈ QGroundControl[software] (substring_relaxed), survey任务相机拍照标记过多导致QGC变慢[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl Android版) -[reports_fault]-> (survey任务相机拍照标记过多导致QGC变慢)`：QGC Android版在survey任务中因相机拍照生成的地图标记过多而变慢、视频流卡顿。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `6.6122s` | HTTP `2` | Tokens `4767`
- 程序实体拦截：`{"entity:rc_board_sensors": "程序拒绝：实体身份或命名不合法", "entity:spi5_external1": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：在rc.board_sensors添加SPI传感器启动命令并加载驱动[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(在rc.board_sensors添加SPI传感器启动命令并加载驱动) -[applied_to]-> (MPU9250)`：通过向rc.board_sensors添加mpu9250启动命令并在multicopter.cmake的DRIVERS段加入imu/mpu9250来加载驱动。
- **未命中 Gold 核心三元组**：
  - `r2`: `(在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU) -[applied_to]-> (PX4)` — PX4 固件支持在 boards/px4/fmu-v5/init/rc.board_sensors 与 multicopter.cmake 中配置并加载外置 MPU9250 SPI 驱动（-S 对应 SPI5 EXTERNAL1）。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.288s` | HTTP `2` | Tokens `3913`
- 实体对齐（relaxed）：切入Offboard时位置剧烈偏移[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), 使用零速度VelocityNedYaw设定点切入Offboard[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [未匹配] `(Offboard模式) -[reports_fault]-> (切入Offboard时位置剧烈偏移)`：飞行中启用Offboard模式时，无人机以全速侧向和向下移动数米，疑似在修正位置。
  - [命中 core `r2`] `(使用零速度VelocityNedYaw设定点切入Offboard) -[mitigates]-> (切入Offboard时位置剧烈偏移)`：改用VelocityNedYaw(0.0, 0.0, 0.0, yaw)作为首个设定点，可实现平滑切入Offboard模式。
- **未命中 Gold 核心三元组**：
  - `r1`: `(MAVSDK Python) -[reports_fault]-> (空中切入 OFFBOARD 模式发生侧下方剧烈偏移)` — 使用 MAVSDK Python 在实机飞行中先发送 PositionNedYaw 再切入 OFFBOARD 模式时，无人机会向侧下方剧烈偏移数米（仿真器中正常）。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.6429s` | HTTP `2` | Tokens `4192`
- 实体对齐（relaxed）：新建Windows用户账户运行QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGC启动无界面且后台进程占用CPU[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC启动无界面且后台进程占用CPU)`：QGroundControl 在 Windows 10 上启动后无 GUI，仅后台进程占用约30% CPU，再次启动报已有实例运行。
  - [未匹配] `(QGroundControl) -[reports_fault]-> (Qt5Sql.dll故障模块)`：事件查看器显示 QGC 启动失败的故障模块为 Qt5Sql.dll。
  - [命中 core `r2`] `(新建Windows用户账户运行QGC) -[mitigates]-> (QGC启动无界面且后台进程占用CPU)`：在 Windows 上新建第二个用户账户并在该账户下运行 QGC，可绕过启动无界面的问题。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.4802s` | HTTP `2` | Tokens `7156`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 调整 ATC_STR_RAT_FF 转向前馈增益[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), 慢速车辆直线路径抖动[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (慢速车辆直线路径抖动)`：ArduRover 在极慢速拖拉机直线行驶时出现路径左右摆动（wobbly path），RCOut 叠加高频噪声。
  - [命中 core `r2`] `(调整 ATC_STR_RAT_FF 转向前馈增益) -[mitigates]-> (慢速车辆直线路径抖动)`：将 ATC_STR_RAT_FF 从 0.7 调至 2.8 后显著改善直线行驶，解决了抖动问题。
  - [未匹配] `(提高 PSC_VEL_FF 速度前馈) -[mitigates]-> (慢速车辆直线路径抖动)`：建议将 PSC_VEL_FF 设为 0.5 以改善慢速车辆的路径摆动。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.4021s` | HTTP `2` | Tokens `6620`
- 实体对齐（relaxed）：TF-Luna[product] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(TF-Luna) -[reports_fault]-> (TF-Luna IIC接入PixHawk1后无法工作)`：用户按教程将TF-Luna以IIC方式接入PixHawk1并更新固件后仍无法工作，怀疑还需额外配置命令。
  - [未匹配] `(TF-Luna IIC接线与RNGFND/PRX参数配置) -[applied_to]-> (TF-Luna)`：教程给出IIC模式接线（pin-4与pin-5接地、SDA/SCL互换）及RNGFND1_TYPE=25、PRX_TYPE=4等参数配置方法。
- **未命中 Gold 核心三元组**：
  - `r1`: `(Benewake TF-Luna) -[connected_to]-> (Pixhawk 1)` — 教程说明需将 TF-Luna Pin4/Pin5 共同接地并互换 SDA/SCL 线序后接入 Pixhawk 1 的 I2C 接口用于避障和定高。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.9273s` | HTTP `2` | Tokens `8628`
- 实体对齐（relaxed）：GPS无法定位（satellites_used为0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 室外开阔处等待2-3分钟获取GNSS定位[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), u-blox Neo-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox Neo-M8N) -[reports_fault]-> (GPS无法定位（satellites_used为0）)`：u-blox Neo-M8N GPS在PX4上gps status显示fix_type为0、satellites_used为0，无法获得定位。
  - [命中 core `r2`] `(室外开阔处等待2-3分钟获取GNSS定位) -[mitigates]-> (GPS无法定位（satellites_used为0）)`：在室外开阔处等待2-3分钟让GNSS模块完成初始化与星座学习后成功获得定位。
- **未命中 Gold 核心三元组**：
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `12.0622s` | HTTP `2` | Tokens `6324`
- 程序实体拦截：`{"entity:spkt_dsm_port": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：FrSky R-XSR[product] ≈ FrSky R-XSR[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(FrSky R-XSR) -[compatible_with]-> (SBUS)`：R-XSR 接收机支持 SBUS 输出，需将默认 CPPM 模式切换为 SBUS 模式（蓝灯常亮）后接入 Pixhawk 4。
- **未命中 Gold 核心三元组**：
  - `r1`: `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)` — 回帖明确指出应将 FrSky R-XSR 的 GND、+5V 与 SBUS_OUT（而非 SBUS_IN）接至 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 接口（S-Port 仅在需遥测时使用）。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.4876s` | HTTP `1` | Tokens `1821`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.0596s` | HTTP `1` | Tokens `2266`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.445s` | HTTP `1` | Tokens `1881`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.4905s` | HTTP `1` | Tokens `1943`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0004s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
