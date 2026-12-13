# research/ — 科研资产与当前状态

更新：2026-12-03（清理已停止的旧曲面探针、薄壁逆设计、历史实验与 MLflow 日志，全面聚焦自由复杂三维曲面 A/B 双主线）。

## 当前主线与保留资产

| 路径 | 状态与用途 |
|---|---|
| `prototypes/contact_repair_evidence/` | **A 线（下游硬闸与可核验修正）**：1D 截面精确锁定/连续验证底座 + 3D 双变量张量积 B-spline 自由曲面可核验局部修正升维 |
| `prototypes/pointcloud_registration/` | **B 线基础（点云配准与叶片模型）**：叶片 STEP 采样、ICP/PCA 与可辨识性诊断 |
| `prototypes/freeform_surface_lab/` | **A/B 串联 3D 自由曲面实验床**（新建）：真 3D 复杂曲面生成/点云-NURBS 重建（B 线）→ 3D 球刀接触可核验局部修正（A 线） |
| `prototypes/shared/` | 共享契约、注册表和评估；包初始化引用，保留 |
| `models/`、`training/`、`quantization/` | 仍有工程侧桥接与测试调用的模型、训练及量化基础设施 |
| `datasets/` | Uniwear、Piecuch、力/振动特征、文献数字化稳定性与 FRF 数据 |
| `multimodal_jepa/` | 工程 DXF 桥接仍使用其中 chamfer 模块，保留 |
| `tests/`、`scripts/` | 科研核心单元测试与导出工具 |

历史决策文档保留在 `../docs/paper_and_competition/`（F0–F17）。

## 环境与测试

- `research/tests/` 使用科研侧 `.venv/`（Python 3.12）：
```powershell
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Set-Location 'D:\灵境制造\research'
& '.\.venv\Scripts\python.exe' -m pytest tests/ -q
```
- 曲面与点云原型（需 OCCT / cadquery）使用系统 Python 3.14。
