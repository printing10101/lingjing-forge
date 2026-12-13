---
name: manufacturing-runout-diagnosis
description: 基于无编码器 4x+1x 消歧与免锤击连续物理频率 FRF 迁移，对三向铣削振动波形进行逐齿跳动载荷不均度诊断与跨转速切削力估计；适用于振动监测异常、刀具偏心排查及变转速工艺评估。
allowed-tools:
  - force_field_diagnose_runout
  - force_field_transfer_frf
---

处理无编码器、无测力计条件下的铣削动态载荷诊断与跨转速预测任务。

调用原则与顺序：

1. 当用户提供三向单转振动周期数据并关注各齿载荷不均、偏心跳动或崩刃风险时，调用 `force_field_diagnose_runout`；必须原样保留返回的 `calibration_mode`、`imbalance_pct`、`dominant_tooth` 与 `risk_level`。
2. 当用户需要在未知目标转速下推导物理频率对齐 MIMO 传递矩阵或执行跨转速验证时，调用 `force_field_transfer_frf`；若返回 `extrapolated_beyond_source_band=true`，必须如实提示存在外推不确定性。

硬性边界约束：

- **不得在未标定模式下将振动幅值当成牛顿力**：当 `force_calibrated=false`（`calibration_mode="uncalibrated_vibration_envelope"`）时，只能报告无量纲载荷不均度与振动包络相对分布，不能声称已测出牛顿力。
- **不得直接修改机床参数或下发 NC**：本技能只输出只读诊断结果与人工复核建议，不直接修改进给倍率、不写入知识库、也不触发任何设备控制或 DNC 下发动作。
- **不做物理校验替代**：逐齿诊断结果不能替代体素切削仿真或现场试切验证。
