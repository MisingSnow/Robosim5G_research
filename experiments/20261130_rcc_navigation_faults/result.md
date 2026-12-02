# 阶段④ · RCC 5G 导航停车与恢复验收

2026-11-30，单台仿真 AGV 完成两轮定向断流、一轮行驶中主动取消，以及 RCC 感知输入过期和 UE 迟到指令的独立验证。上行中断由 RCC 先发零，下行中断由 UE 在本地发零。两轮恢复后均保持停车，定向取消旧目标并发送不同 UUID 的新目标后，车辆重新起步并到达 A。

## 停车和恢复

两轮从同一出生点向 A `(1.20 m, 0 m, 0 rad)` 行驶，注入时车体线速度分别为 0.193 和 0.201 m/s。中断持续约 6 秒，试前里程计实时系数分别为 0.359 和 0.490。采用阶段③的 OAI RFsim、单车默认地图、AGV 参数与 RCC 导航配置。所有表内时间均为墙钟。停稳时间取里程计线速度低于 0.01 m/s、角速度低于 0.01 rad/s 并连续保持至少 0.5 秒的首个采样点。本轮判据要求 6 秒内确认停稳，累计里程计行驶距离在 0.50 m 内。[事前判据](protocol.md) · [地图及参数指纹](preflight/nav-runtime.sha256) · [运行镜像](preflight/image-ids.txt) · [单调时钟核对](preflight/shared-monotonic-clock.txt)

| 工况 | 从最后有效输入的应用观测到持续发零 | 从断流生效到持续发零 | 从断流生效到车体停稳 | 停车距离 |
| --- | ---: | ---: | ---: | ---: |
| 感知上行中断 | RCC 1.083 s，门槛 1.20 s | 0.902 s | 3.260 s | 0.305 m |
| 速度下行中断 | UE 0.792 s，门槛 0.95 s | 0.747 s | 3.477 s | 0.239 m |

![定向断流停车时间线](assets/stop-timeline.png)

- **感知上行。** UE TUN 的感知发布端口命中 52,168 个 UDP 包。中断窗口内 RCC 没有记录到有效扫描、里程计或时钟，UE 仍然收到 113 条在断流后新生成的下行速度消息。RCC 门控对旧 UUID 报扫描输入过期，3.779 秒时车体满足连续停稳条件。[复算记录](rounds/uplink/verification.json) · [RCC 门控日志](rounds/uplink/rcc-gate.log) · [注入和恢复时间](rounds/uplink/interruption.jsonl)
- **速度下行。** UE TUN 的速度发布端口命中 374 个 UDP 包。中断窗口内 UE 未收到新生成的远程速度，而 RCC 仍有非零速度输出，并记录了 24 帧有效扫描、45 条里程计和 55 条时钟的降频观察样本。UE 门控对旧 UUID 报远程速度指令超时，3.994 秒时车体满足连续停稳条件。[复算记录](rounds/downlink/verification.json) · [UE 门控日志](rounds/downlink/ue-gate.log) · [注入和恢复时间](rounds/downlink/interruption.jsonl)
- **恢复。** 两轮均等到新鲜感知与速度消息恢复后，再观察约 2.25 秒。旧 UUID 仍处于 `EXECUTING`，UE 持续发零，首尾里程计位置相同。随后按原 UUID 取消，旧目标返回 `CANCELED`。向同一终点发送新的 UUID 后，两轮均观测到重新运动并收到 `SUCCEEDED`。[上行目标记录](rounds/uplink/timeline.json) · [下行目标记录](rounds/downlink/timeline.json)
- **主动取消。** A 到 C 的转向起步段中，车体线速度为 0.053 m/s，角速度为 0.213 rad/s。请求取消后约 0.009 秒观察到 UE 持续发零，约 0.013 秒返回 `CANCELED`，约 1.094 秒开始持续停稳，累计行驶约 0.009 m。该轮在转向起步时触发，两轮断流在直行时触发。[取消记录](rounds/active-cancel/old-goal.jsonl) · [复算记录](rounds/active-cancel/verification.json)

## 单项保护验证

- **RCC 输入过期。** 在独立 ROS 域运行已安装的 RCC 门控，其他输入和原始速度持续发布。单独停发扫描、里程计和时钟，分别在最后发送后 1.066、1.058、1.045 墙钟秒出零。单独停发 `odom → base_footprint` 动态 TF，在合成实时系数 0.5 下约 1.016 仿真秒出零，折合 2.033 墙钟秒。四轮门控日志均命中预期原因。[原始验证](preflight/rcc-inputs-isolated.json) · [复现脚本](evidence_tools/robosim-stage4-rcc-inputs.sh)
- **UE 迟到、重复和乱序。** 在独立 ROS 域运行已安装的 UE 门控并保持同一活跃 UUID。先确认新鲜指令通过，随后分别拒绝约 1.000 秒前生成、时间戳相同和时间戳回退的三条已观测输入，最后仍接受新的合法命令。发送取消状态后输出零速。[原始验证](preflight/stale-isolated.json) · [复现脚本](evidence_tools/robosim-stage4-stale.sh)

## 采集范围和收尾

先按 DDS 发布者 GUID 和 UE TUN 抓包定位本轮源端口，再按方向、接口、UE/RCC 地址和该端口定向中断。上行匹配 UE 桥的 UDP 源端口 41046，下行匹配 RCC 速度门控的 UDP 源端口 49792。包数为对应规则的命中计数。应用日志窗口去除了断流起止各 0.2 秒，RCC 的扫描、里程计、时钟按各自最多 10 Hz 保存逐条日志。停稳由 UE 里程计判断。[上行端口证据](rounds/uplink/pilot-ports.json) · [下行端口证据](rounds/downlink/pilot-ports.json) · [本机抓包校验索引](preflight/pcap-index.tsv) · [阶段③完整链路证据](../20261126_rcc_navigation_offload/stage3_5g/result.md)

前置上行抓包曾因日志输出路径写法退出，未发目标。首个下行试跑的地址方向写反，规则计数为零，该轮已清理并作废。修正后通过正常入口重置到同一起点才重新采集。各有效轮的规则前后快照一致。最终仍为 RCC 5G 模式，车体静止，导航目标已结束。[上行试跑记录](rounds/uplink-pilot-precheck.log) · [无效下行规则与清理](rounds/downlink-rule-precheck/interruption.jsonl) · [最终防火墙状态](preflight/final-firewall.txt) · [导航模式](preflight/final-navigation-mode.txt) · [最终里程计](preflight/final-agv-twist.yaml) · [最终目标状态](preflight/final-action-status.json)

## 离线复核

在仓库根目录运行以下命令。第一个工具只读取已归档日志并更新每轮 `verification.json`。绘图脚本需要 Matplotlib 和 Noto Sans CJK 字体。

```bash
stage=experiments/20261130_rcc_navigation_faults
python3 "$stage/evidence_tools/verify_trial.py" "$stage/rounds/uplink" up
python3 "$stage/evidence_tools/verify_trial.py" "$stage/rounds/downlink" down
python3 "$stage/evidence_tools/verify_trial.py" "$stage/rounds/active-cancel" cancel
python3 "$stage/evidence_tools/plot_faults.py"
```

两轮定向断流和主动取消各有一次有效完整记录。RCC 单项输入及 UE 时间戳结果来自隔离环境。阶段⑤按同图、同路线采集 A/B/C 正式对照。
