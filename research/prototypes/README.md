# prototypes/ — 原型状态

更新：2026-12-03（已清理所有旧曲面停滞原型与薄壁逆设计，收束到 A/B 双主线）。

| 目录 | 当前定位 |
|---|---|
| `freeform_surface_lab/` | **A/B 串联 3D 自由复杂曲面实验床**：B 线（3D 自由曲面生成 + 点云/网格到多参数 B-spline 重建 + STEP 导出）与 A 线（真 3D 双变量 B-spline 球刀干涉检测、精确边界锁定与局部最小改动修正） |
| `contact_repair_evidence/` | **A 线 1D 数学验证底座**：精确有理数零空间锁定、连续域 Bernstein 验证与 minimax 求解器（已独立内聚 `geometry.py` / `kernel.py`） |
| `pointcloud_registration/` | **B 线叶片点云配准探针**：NACA 叶片 STEP 采样、PCA/ICP 与可辨识性诊断 |
| `shared/` | 共享契约、注册表和评估；包初始化引用，保留 |
