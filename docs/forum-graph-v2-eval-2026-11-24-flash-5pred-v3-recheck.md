# forum-graph-v2 评测报告（forum-gold-v2）

## 一、运行概览

- **评测集版本**：`forum-gold-v2` (`status=human_reviewed`, `20` 主题)
- **评测时间**：`2026-11-24T13:54:27.862356+00:00`
- **模型与策略**：`deepseek-v4.1-flash` / `forum-graph-v2:e3def7342afc85acd5fb4ac5`
- **并发与缓存模式**：`concurrency=4`, `cold_start=True`, `batch_wall_s=35.962s`
- **调用与 Token 消耗**：HTTP 调用 `32` 次（缓存复用 `0` 次），总 Token `86865` （prompt `74381` + completion `12484`）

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
| `strict` | 53.1% | 69.6% | 60.2% | 10/14 (71.4%) | 16 | 1 | 32 | 23 | 0 |
| `relaxed` | 71.9% | 91.3% | 80.4% | 13/14 (92.9%) | 21 | 2 | 32 | 23 | 0 |

### 3. 结构合规性

- 失败条目（`failed_items`）：`[]`
- 超过 3 条上限（`over_limit_items`）：`[]`
- 判 `extract` 但产出 0 条关系（`empty_extract_items`）：`[]`
- 非 `extract` 仍残余实体/关系（`non_empty_non_extract_items`）：`[]`

## 三、逐主题评测明细（按 Relaxed / Strict 展示）

| ID | 主题 | Gold -> Pred | Wall | Calls/Tok | Strict (Core/Valid/Pred) | Relaxed (Core/Valid/Pred) |
|---|---|---|---:|---:|---|---|
| `FGV2-001` | forum:discuss.ardupilot.org:125242 | `extract` -> `extract` (OK) | 8.1049s | 2 / 6153 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-002` | forum:discuss.ardupilot.org:125574 | `extract` -> `extract` (OK) | 9.5573s | 2 / 4421 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-003` | forum:discuss.ardupilot.org:125499 | `extract` -> `extract` (OK) | 10.3375s | 2 / 4623 | 2/2/3 (gold 2) | 2/2/3 |
| `FGV2-004` | forum:discuss.ardupilot.org:93416 | `extract` -> `extract` (OK) | 8.4138s | 2 / 4483 | 0/1/2 (gold 1) | 0/1/2 |
| `FGV2-005` | forum:discuss.ardupilot.org:125637 | `extract` -> `extract` (OK) | 9.0213s | 2 / 5228 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-006` | forum:discuss.px4.io:24376 | `extract` -> `extract` (OK) | 8.7013s | 2 / 4403 | 1/1/2 (gold 1) | 1/1/2 |
| `FGV2-007` | forum:discuss.px4.io:24518 | `extract` -> `extract` (OK) | 7.9856s | 2 / 4057 | 1/1/2 (gold 1) | 1/1/2 |
| `FGV2-008` | forum:discuss.px4.io:10176 | `extract` -> `extract` (OK) | 8.1587s | 2 / 5364 | 1/1/2 (gold 1) | 1/1/2 |
| `FGV2-009` | forum:discuss.px4.io:24064 | `extract` -> `extract` (OK) | 8.648s | 2 / 4396 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-010` | forum:discuss.px4.io:22525 | `extract` -> `extract` (OK) | 6.9137s | 2 / 4170 | 2/2/2 (gold 2) | 2/2/2 |
| `FGV2-011` | forum:discuss.ardupilot.org:143014 | `extract` -> `extract` (OK) | 8.0969s | 2 / 7261 | 0/0/3 (gold 2) | 2/2/3 |
| `FGV2-012` | forum:discuss.ardupilot.org:97957 | `extract` -> `extract` (OK) | 11.9219s | 2 / 7535 | 0/0/1 (gold 1) | 1/1/1 |
| `FGV2-013` | forum:discuss.px4.io:25365 | `extract` -> `extract` (OK) | 9.5971s | 2 / 9295 | 1/1/3 (gold 3) | 2/2/3 |
| `FGV2-014` | forum:discuss.px4.io:22658 | `extract` -> `extract` (OK) | 10.2668s | 2 / 6833 | 0/0/3 (gold 1) | 1/2/3 |
| `FGV2-015` | forum:discuss.ardupilot.org:125125 | `skip` -> `skip` (OK) | 1.7335s | 1 / 2005 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-016` | forum:discuss.ardupilot.org:144246 | `skip` -> `skip` (OK) | 2.0982s | 1 / 2441 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-017` | forum:discuss.px4.io:23412 | `skip` -> `skip` (OK) | 1.7061s | 1 / 2065 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-018` | forum:discuss.px4.io:50142 | `skip` -> `skip` (OK) | 1.8203s | 1 / 2132 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-019` | forum:discuss.ardupilot.org:123179 | `defer` -> `defer` (OK) | 0.0003s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |
| `FGV2-020` | forum:discuss.px4.io:25183 | `defer` -> `defer` (OK) | 0.0001s | 0 / 0 | 0/0/0 (gold 0) | 0/0/0 |

### FGV2-001 · How can I see parameters number (not value) from Mission Planner? (`forum:discuss.ardupilot.org:125242`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.1049s` | HTTP `2` | Tokens `6153`
- 实体对齐（relaxed）：MAVLink[protocol] ≈ MAVLink[protocol] (exact_or_compat_alias), Mission Planner[software] ≈ Mission Planner[software] (exact_or_compat_alias), PARAM_SET 消息未生效（target_system 为 0）[fault] ≈ MAVLink 参数设置未生效[fault] (phrase_strict), 设置 MAVLink target_system 为目标系统 ID[method] ≈ 以参数名作为 param_id 并配置 target_system[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(MAVLink) -[reports_fault]-> (PARAM_SET 消息未生效（target_system 为 0）)`：用户通过 Java 发送 MAVLink PARAM_SET 设置 RTL_ALT 未生效，调试显示 target_system 为 0。
  - [命中 core `r2`] `(设置 MAVLink target_system 为目标系统 ID) -[mitigates]-> (PARAM_SET 消息未生效（target_system 为 0）)`：回复指出消息的 target_system 为 0，需按 MAVLink ID 分配规则指定目标系统。
  - [未匹配] `(Mission Planner) -[compatible_with]-> (ArduPilot)`：Mission Planner 可显示 ArduPilot 参数名与值，param_id 即参数名。

### FGV2-002 · GPS NMEA communication reconnects over and over again (`forum:discuss.ardupilot.org:125574`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.5573s` | HTTP `2` | Tokens `4421`
- 实体对齐（relaxed）：启用DTM/HDT等NMEA数据流[method] ≈ 启用 DTM/HDT 等多类 NMEA 数据流[method] (phrase_strict), NMEA GPS[protocol] ≈ NMEA GPS[protocol] (exact_or_compat_alias), NMEA GPS信号反复断连重连[fault] ≈ NMEA GPS 通信反复断开重连[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(NMEA GPS) -[reports_fault]-> (NMEA GPS信号反复断连重连)`：外部NMEA GPS经RS232转UART接入飞控后，GPSSTATE=3仅维持1-2秒便反复丢失并重连。
  - [命中 core `r2`] `(启用DTM/HDT等NMEA数据流) -[mitigates]-> (NMEA GPS信号反复断连重连)`：发帖者确认根因是GPS接收机仅发送GGA数据流不足，需启用DTM、HDT等其他NMEA语句后问题解决。

### FGV2-003 · Speedybee f405 wing mini S1/S2 output only (`forum:discuss.ardupilot.org:125499`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.3375s` | HTTP `2` | Tokens `4623`
- 实体对齐（relaxed）：刷写正确板卡固件[method] ≈ 刷写 SpeedyBee F405 Wing 对应固件[method] (phrase_strict), S3-S9 舵机输出无信号[fault] ≈ S3-S9 舵机通道无输出[fault] (phrase_strict), Speedybee F405 Wing Mini[product] ≈ SpeedyBee F405 Wing Mini[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedybee F405 Wing Mini) -[reports_fault]-> (S3-S9 舵机输出无信号)`：Speedybee F405 Wing Mini 在 ArduPlane 下仅 S1/S2 有输出，S3 及之后引脚信号电压接近 0V，舵机/电调均不工作。
  - [命中 core `r2`] `(刷写正确板卡固件) -[mitigates]-> (S3-S9 舵机输出无信号)`：用户通过改刷正确固件解决输出问题：SBF405wing mini 应使用非 mini 版同名板卡的固件，F405 Mini 指另一块板。
  - [未匹配] `(ArduPlane) -[compatible_with]-> (Speedybee F405 Wing Mini)`：Speedybee F405 Wing Mini 需配用非 mini 版同名板卡的 ArduPlane 固件才能正常驱动 S3-S9 输出。

### FGV2-004 · Is it possible to use FrSky F-bus on ardupilot platforms (`forum:discuss.ardupilot.org:93416`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.4138s` | HTTP `2` | Tokens `4483`
- 实体对齐（relaxed）：FrSky F-bus 与 Matek H743 通信失败[fault] ≈ FrSky F-Bus 通信无法建立[fault] (phrase_strict), FrSky F-port[protocol] ≈ FrSky F-Port[protocol] (exact_or_compat_alias), Matek H743[product] ≈ Matek H743[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(FrSky F-bus) -[reports_fault]-> (FrSky F-bus 与 Matek H743 通信失败)`：用户报告无法让 FrSky F-bus 与 Matek H743 通信，而 F-port 和 S-port 可以正常通信。
  - [命中 acceptable `a1`] `(FrSky F-port) -[compatible_with]-> (Matek H743)`：用户表示在 Matek H743 上 F-port 和 S-port 可以正常通信。
- **未命中 Gold 核心三元组**：
  - `r1`: `(Matek H743) -[reports_fault]-> (FrSky F-Bus 通信无法建立)` — 发帖人在 Matek H743 飞控与 ArduPlane 平台上无法建立 FrSky F-Bus 协议通信。

### FGV2-005 · Speedy Bee F405 UART6 Connector (`forum:discuss.ardupilot.org:125637`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.0213s` | HTTP `2` | Tokens `5228`
- 程序实体拦截：`{"entity:uart6": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：UART6 顶部焊盘无 5V 且 TX6/RX6 不可用[fault] ≈ UART6 焊盘外接无输出/不工作[fault] (phrase_strict), Speedy Bee F405 Wing[product] ≈ SpeedyBee F405 Wing[product] (exact_or_compat_alias), 移动无线板背面 UART6 跳线以启用顶部焊盘[method] ≈ 改动无线板背面 UART6 跳线切换串口[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(Speedy Bee F405 Wing) -[reports_fault]-> (UART6 顶部焊盘无 5V 且 TX6/RX6 不可用)`：用户报告 Speedy Bee F405 Wing 顶部 UART6 焊盘没有 5V，且不确定 TX6/RX6 是否可用，文档几乎缺失。
  - [命中 core `r2`] `(移动无线板背面 UART6 跳线以启用顶部焊盘) -[mitigates]-> (UART6 顶部焊盘无 5V 且 TX6/RX6 不可用)`：回复指出 TX6/RX6 默认由无线板占用，需移动无线板背面的 UART6 跳线才能使用顶部焊盘。

### FGV2-006 · OFFBOARD Mode Rejected in Motion Capture (`forum:discuss.px4.io:24376`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.7013s` | HTTP `2` | Tokens `4403`
- 实体对齐（relaxed）：OFFBOARD模式切换被拒绝[fault] ≈ 动捕环境下切换 OFFBOARD 模式被拒绝[fault] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(PX4) -[reports_fault]-> (OFFBOARD模式切换被拒绝)`：在Optitrack动捕房间内通过RC切换OFFBOARD时PX4返回CRITICAL REJECT OFFBOARD并自动切回ALTCTL。
  - [未匹配] `(MAVSDK) -[compatible_with]-> (PX4)`：用户使用MAVSDK Python API向PX4发送动捕视觉位置估计与位置速度设定点。

### FGV2-007 · QGC on Android slows down during survey mission (`forum:discuss.px4.io:24518`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `7.9856s` | HTTP `2` | Tokens `4057`
- 实体对齐（relaxed）：QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC 测绘任务中应用变慢与视频卡顿[fault] ≈ 测绘任务中 Android 端 QGC 卡顿及图传掉帧[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC 测绘任务中应用变慢与视频卡顿)`：QGroundControl Android 版在 Siyi MK15 上执行测绘航线时飞行 4-6 分钟后应用变慢、视频流卡顿并逐渐恶化。
  - [未匹配] `(QGroundControl) -[compatible_with]-> (ArduPilot)`：系统为 Pixhawk Orange Cube 运行 ArduPilot 4.07，并通过 QGC 连接使用。

### FGV2-008 · Adding a new SPI sensor (`forum:discuss.px4.io:10176`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.1587s` | HTTP `2` | Tokens `5364`
- 程序实体拦截：`{"entity:spi5_external1": "程序拒绝：实体身份或命名不合法", "entity:rc_board_sensors": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：在 rc.board_sensors 添加启动命令并编译驱动[method] ≈ 在 rc.board_sensors 与 SPI5 EXTERNAL1 启用外置 IMU[method] (phrase_strict), PX4[software] ≈ PX4[software] (exact_or_compat_alias)
- **模型输出三元组**：
  - [未匹配] `(MPU9250) -[connected_to]-> (PX4 FMU-V5)`：用户计划将外部 MPU9250 通过外部 SPI 总线连接到 PX4 FMU-V5 飞控。
  - [命中 core `r2`] `(在 rc.board_sensors 添加启动命令并编译驱动) -[applied_to]-> (PX4)`：通过在 rc.board_sensors 中添加 mpu9250 启动命令并在 multicopter.cmake 的 DRIVERS 段加入驱动来启用外部 SPI 传感器。

### FGV2-009 · Start offboard mode in flight (`forum:discuss.px4.io:24064`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.648s` | HTTP `2` | Tokens `4396`
- 程序实体拦截：`{"entity:offboard_mode": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：MAVSDK Python[software] ≈ MAVSDK Python[software] (exact_or_compat_alias), 切入 Offboard 模式时位置突跳[fault] ≈ 空中切入 OFFBOARD 模式发生侧下方剧烈偏移[fault] (phrase_strict), 用零速度设定点切入 Offboard 模式[method] ≈ 切入前间隔发送两次零速度 VelocityNedYaw 设定点[method] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(MAVSDK Python) -[reports_fault]-> (切入 Offboard 模式时位置突跳)`：使用 MAVSDK/Python 在飞行中启用 offboard 模式时，无人机以全速侧向并下坠数米，疑似在修正位置。
  - [命中 core `r2`] `(用零速度设定点切入 Offboard 模式) -[mitigates]-> (切入 Offboard 模式时位置突跳)`：改用 VelocityNedYaw(0.0, 0.0, 0.0, yaw) 作为首个设定点后，切入 offboard 模式过渡平滑；若命令未执行可重复调用并间隔一秒。

### FGV2-010 · QGC doesn't start up anymore (`forum:discuss.px4.io:22525`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `6.9137s` | HTTP `2` | Tokens `4170`
- 程序实体拦截：`{"entity:qt5sql_dll": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：新建 Windows 用户运行 QGC[method] ≈ 在 Windows 新建第二个用户账号运行 QGC[method] (phrase_strict), QGroundControl[software] ≈ QGroundControl[software] (exact_or_compat_alias), QGC 启动无界面且后台进程占用 CPU[fault] ≈ QGC 启动无界面且后台高占用报错重复实例[fault] (phrase_strict)
- **模型输出三元组**：
  - [命中 core `r1`] `(QGroundControl) -[reports_fault]-> (QGC 启动无界面且后台进程占用 CPU)`：QGroundControl 在 Windows 10 更新后无法启动，后台进程占用约 30% CPU 且无 GUI，再次启动报另一实例已运行。
  - [命中 core `r2`] `(新建 Windows 用户运行 QGC) -[mitigates]-> (QGC 启动无界面且后台进程占用 CPU)`：用户通过在同一 PC 上新建第二个 Windows 用户并在该账户下运行 QGC，作为绕过启动故障的变通方案。

### FGV2-011 · Reduce update rate of servo (`forum:discuss.ardupilot.org:143014`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `8.0969s` | HTTP `2` | Tokens `7261`
- 实体对齐（relaxed）：ArduRover[software] ≈ ArduRover[software] (exact_or_compat_alias), 调整转向速率前馈增益[method] ≈ 调高转向速率前馈 ATC_STR_RAT_FF 等控制参数[method] (phrase_strict), 直线行驶摆动（wobbly path）[fault] ≈ 低速无人车直线循迹摆动与转向输出抖动[fault] (phrase_relaxed_single)
- **模型输出三元组**：
  - [命中 core `r1`] `(ArduRover) -[reports_fault]-> (直线行驶摆动（wobbly path）)`：用户报告 ArduRover 在极慢速拖拉机直线行驶时转向输出叠加噪声，形成轻微摆动路径。
  - [命中 core `r2`] `(调整转向速率前馈增益) -[mitigates]-> (直线行驶摆动（wobbly path）)`：将 ATC_STR_RAT_FF 从 0.7 改为 2.8 后直线行驶精度大幅提升，问题解决。
  - [未匹配] `(调整位置控制器速度前馈) -[mitigates]-> (直线行驶摆动（wobbly path）)`：建议将 PSC_VEL_FF 设为 0.5 以缓解轻微摆动路径。

### FGV2-012 · Application of TF-Luna IIC in PixHawk1 (ArduPilot Firmware) (`forum:discuss.ardupilot.org:97957`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `11.9219s` | HTTP `2` | Tokens `7535`
- 实体对齐（relaxed）：PixHawk1[product] ≈ Pixhawk 1[product] (exact_or_compat_alias), TF-Luna[component] ≈ Benewake TF-Luna[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(TF-Luna) -[connected_to]-> (PixHawk1)`：TF-Luna 通过 IIC 接口接入 PixHawk1，需将 pin-4 与 pin-5 接地并互换 SDA/SCL 接线。

### FGV2-013 · No GPS Lock Issue (`forum:discuss.px4.io:25365`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `9.5971s` | HTTP `2` | Tokens `9295`
- 实体对齐（relaxed）：GPS 无定位（fix_type=0，satellites_used=0）[fault] ≈ GPS 通信正常但无法定位（satellites_used=0）[fault] (phrase_strict), 户外等待 GNSS 初始化定位[method] ≈ 移至开阔室外等待 GNSS 星历搜星初始化[method] (phrase_strict), u-blox NEO-M8N[component] ≈ u-blox NEO-M8N[product] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 core `r1`] `(u-blox NEO-M8N) -[reports_fault]-> (GPS 无定位（fix_type=0，satellites_used=0）)`：gps status 显示协议 UBX、端口 /dev/ttyS0 通信正常，但 fix_type 为 0、satellites_used 为 0，GPS 无法获得定位。
  - [命中 core `r2`] `(户外等待 GNSS 初始化定位) -[mitigates]-> (GPS 无定位（fix_type=0，satellites_used=0）)`：在户外开阔处等待两三分钟让 GNSS 完成初始化后，用户报告问题解决。
  - [未匹配] `(使用原厂线缆直连飞控并逐一排查附加接线) -[mitigates]-> (GPS 无定位（fix_type=0，satellites_used=0）)`：建议先仅用原厂线缆将 GPS 等外设直连 Pixhawk、移除面包板附加接线，再逐一加回以定位故障源。
- **未命中 Gold 核心三元组**：
  - `r3`: `(u-blox NEO-M8N) -[compatible_with]-> (PX4)` — PX4 可通过 /dev/ttyS0 串口与 UBX 协议正常识别并读取 u-blox NEO-M8N GPS 模块数据。

### FGV2-014 · Pixhawk 4 SPKT/DSM Connection Spektrum Receiver/Transmitter (`forum:discuss.px4.io:22658`)
- 决策：`extract` vs 预测 `extract` (`technical_information`) | 耗时 `10.2668s` | HTTP `2` | Tokens `6833`
- 程序实体拦截：`{"entity:spkt_dsm_port": "程序拒绝：实体身份或命名不合法"}`
- 实体对齐（relaxed）：Pixhawk 4[product] ≈ Pixhawk 4[product] (exact_or_compat_alias), FrSky R-XSR[product] ≈ FrSky R-XSR[component] (exact_or_compat_alias), Spektrum SPM4650[product] ≈ Spektrum SPM4650[component] (exact_or_compat_alias)
- **模型输出三元组**：
  - [命中 acceptable `a2`] `(Spektrum SPM4650) -[connected_to]-> (Pixhawk 4)`：SPM4650 的 S 信号线接 Pixhawk 4 DSM/SBUS 端口第 2 脚，+ 接第 4 脚 3.3V，- 接第 5 脚 GND。
  - [命中 core `r1`] `(FrSky R-XSR) -[connected_to]-> (Pixhawk 4)`：R-XSR 的 GND、+5V、SBUS_OUT 三线接 Pixhawk 4 的 DSM/SBUS RC 或 PPM RC 端口。
  - [未匹配] `(接收机信号线接飞控 SBUS/DSM 端口并切换 SBUS/CPPM 模式) -[applied_to]-> (Pixhawk 4)`：通过将接收机信号线接到 SBUS/DSM 端口，并按 LED 指示把 R-XSR 从默认 CPPM 切换为 SBUS 模式，完成接收机与 Pixhawk 4 的连接配置。

### FGV2-015 · End of Project Clearance Sale (`forum:discuss.ardupilot.org:125125`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.7335s` | HTTP `1` | Tokens `2005`

### FGV2-016 · Hiring — Autonomous Waypoint Programmer for Residential Property (Orange County, CA) | Paid Project (`forum:discuss.ardupilot.org:144246`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `2.0982s` | HTTP `1` | Tokens `2441`

### FGV2-017 · QGC Dev Call: August 06, 2021 (`forum:discuss.px4.io:23412`)
- 决策：`skip` vs 预测 `skip` (`no_usable_information`) | 耗时 `1.7061s` | HTTP `1` | Tokens `2065`

### FGV2-018 · Chargebotic: Looking for "Founding Engineer (equity) and Engineering Interns (unpaid)" for a part-time position, remote / on site (`forum:discuss.px4.io:50142`)
- 决策：`skip` vs 预测 `skip` (`unrelated`) | 耗时 `1.8203s` | HTTP `1` | Tokens `2132`

### FGV2-019 · Single Copter software change to horizontal flight (`forum:discuss.ardupilot.org:123179`)
- 决策：`defer` vs 预测 `defer` (`topic_too_long`) | 耗时 `0.0003s` | HTTP `0` | Tokens `0`

### FGV2-020 · Am getting this error while running qgc (`forum:discuss.px4.io:25183`)
- 决策：`defer` vs 预测 `defer` (`unparsed_attachment`) | 耗时 `0.0001s` | HTTP `0` | Tokens `0`
