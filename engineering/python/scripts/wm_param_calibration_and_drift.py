"""新工况少样本截距校准（含预测区间）与刀具磨损时间漂移检验.

承接 ``wm_param_predictor.py`` 的分层对数幂律模型：
``log y = a_condition + b_ap·log ap + b_ae·log ae``

1. **少样本截距校准与不确定性估计**：
   - 已知工况已识别斜率 ``(b_ap, b_ae)`` 与组内残差标准差 ``sigma_log``；
   - 对未知新工况，仅需 ``k`` 条校准样本即可估计新截距 ``a_new``，并给出
     基于 ``sigma_log * sqrt(1 + 1/k)`` 的 log 空间 95% 预测区间；
   - 通过留一工况交叉验证对比 ``k=0``（总体截距回退）、``few_shot_hier``（斜率迁移）
     与 ``few_shot_scratch``（仅用 k 条样本从零拟合）的学习曲线。

2. **刀具磨损时间漂移核查**：
   - 检验分层模型残差是否随组内实验序号 ``index``（1..25）或全局顺序单调漂移，
     并评估加入线性顺序项后对组内留一组合预测精度的影响。
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from wm_external_action_probe import ridge_fit, ridge_predict  # noqa: E402
from wm_param_predictor import _fit_slopes, _intercepts, _log_features, _select_lambda  # noqa: E402

RESPONSES = ("force_rms", "noise_rms")
DEFAULT_K_VALUES = (1, 2, 3, 5, 10, 15)


def _estimate_sigma_log(train_rows: list[dict], response: str, slopes: dict, per_group: dict[str, float]) -> float:
    """用训练工况组内残差估计 log 空间无偏标准差。"""
    residuals = [
        math.log(row[response])
        - (per_group[row["group"]] + slopes["b_ap"] * math.log(row["ap"]) + slopes["b_ae"] * math.log(row["ae"]))
        for row in train_rows
    ]
    dof = max(len(residuals) - len(per_group) - 2, 1)
    return float(math.sqrt(sum(r * r for r in residuals) / dof))


def calibrate_intercept(
    slopes: dict,
    cal_rows: list[dict],
    response: str,
    *,
    sigma_log: float | None = None,
) -> dict:
    """利用已知斜率，由新工况的 k 条校准样本估计新工况截距。"""
    if not cal_rows:
        raise ValueError("校准样本不能为空")
    residuals = [
        math.log(row[response]) - slopes["b_ap"] * math.log(row["ap"]) - slopes["b_ae"] * math.log(row["ae"])
        for row in cal_rows
    ]
    k = len(residuals)
    intercept = float(np.mean(residuals))
    result = {"intercept": intercept, "k": k}
    if sigma_log is not None:
        result["sigma_log"] = float(sigma_log)
        result["sigma_pred_log"] = float(sigma_log * math.sqrt(1.0 + 1.0 / k))
    return result


def predict_with_interval(
    slopes: dict,
    intercept: float,
    *,
    ap: float,
    ae: float,
    sigma_log: float,
    k_cal: int,
    z: float = 1.96,
) -> dict:
    """单点预测与 log 空间正态近似预测区间。"""
    if ap <= 0 or ae <= 0:
        raise ValueError("ap/ae 必须为正")
    if k_cal < 0 or sigma_log < 0:
        raise ValueError("k_cal 与 sigma_log 不能为负")
    mu_log = intercept + slopes["b_ap"] * math.log(ap) + slopes["b_ae"] * math.log(ae)
    scale = math.sqrt(1.0 + (1.0 / k_cal if k_cal > 0 else 0.0))
    half_width = z * sigma_log * scale
    return {
        "pred": float(math.exp(mu_log)),
        "lower": float(math.exp(mu_log - half_width)),
        "upper": float(math.exp(mu_log + half_width)),
        "sigma_pred_log": float(sigma_log * scale),
    }


def _r2_and_mae(preds: np.ndarray, actuals: np.ndarray, baseline_mean: float) -> tuple[float, float, float]:
    sse = float(((preds - actuals) ** 2).mean())
    sst_hold = float(((actuals - actuals.mean()) ** 2).mean())
    sst_train = float(((actuals - baseline_mean) ** 2).mean())
    r2_vs_train_mean = 1.0 - sse / max(sst_train, 1e-12)
    r2_vs_hold_mean = 1.0 - sse / max(sst_hold, 1e-12)
    mae = float(np.abs(preds - actuals).mean())
    return r2_vs_train_mean, r2_vs_hold_mean, mae


def _fit_scratch(cal_rows: list[dict], response: str) -> dict:
    x = np.array([_log_features(row, None) for row in cal_rows])
    log_y = np.log(np.array([row[response] for row in cal_rows]))
    lam = _select_lambda(x, log_y) if len(cal_rows) >= 5 else 1e-2
    return ridge_fit(x, log_y, lam)


def evaluate_few_shot_calibration(
    samples: list[dict],
    response: str,
    *,
    k_values: tuple[int, ...] = DEFAULT_K_VALUES,
    repeats: int = 50,
    seed: int = 42,
) -> dict:
    """留一工况交叉验证：评估 k 条新工况样本校准截距的学习曲线与区间覆盖率。"""
    groups = sorted({row["group"] for row in samples})
    rng = np.random.default_rng(seed)

    # k=0 基线（回退总体截距）
    zero_r2_train, zero_r2_hold, zero_mae, zero_cov = [], [], [], []
    per_fold_cache = []
    for group in groups:
        train_rows = [row for row in samples if row["group"] != group]
        hold_rows = [row for row in samples if row["group"] == group]
        ref_groups = sorted({row["group"] for row in train_rows})
        slopes = _fit_slopes(train_rows, response, reference_groups=ref_groups)
        per_group, overall = _intercepts(train_rows, response, slopes)
        sigma_log = _estimate_sigma_log(train_rows, response, slopes, per_group)
        train_mean = float(np.mean([row[response] for row in train_rows]))

        preds, lowers, uppers, actuals = [], [], [], []
        for row in hold_rows:
            out = predict_with_interval(slopes, overall, ap=row["ap"], ae=row["ae"], sigma_log=sigma_log, k_cal=0)
            preds.append(out["pred"])
            lowers.append(out["lower"])
            uppers.append(out["upper"])
            actuals.append(row[response])
        preds_a, lowers_a, uppers_a, actuals_a = map(np.array, (preds, lowers, uppers, actuals))
        r2_tr, r2_hd, mae = _r2_and_mae(preds_a, actuals_a, train_mean)
        zero_r2_train.append(r2_tr)
        zero_r2_hold.append(r2_hd)
        zero_mae.append(mae)
        zero_cov.append(float(np.mean((actuals_a >= lowers_a) & (actuals_a <= uppers_a))))
        per_fold_cache.append((group, hold_rows, slopes, sigma_log, train_mean))

    learning_curve = {
        "0": {
            "hier_r2_vs_train_mean": float(np.mean(zero_r2_train)),
            "hier_r2_vs_hold_mean": float(np.mean(zero_r2_hold)),
            "hier_mae_mean": float(np.mean(zero_mae)),
            "coverage_95": float(np.mean(zero_cov)),
        }
    }

    for k in k_values:
        hier_r2_tr, hier_r2_hd, hier_mae, cov_95 = [], [], [], []
        scratch_r2_hd, scratch_mae = [], []
        for _, hold_rows, slopes, sigma_log, train_mean in per_fold_cache:
            if k >= len(hold_rows):
                continue
            for _ in range(repeats):
                idx = rng.choice(len(hold_rows), size=k, replace=False)
                idx_set = set(idx.tolist())
                cal_rows = [hold_rows[i] for i in range(len(hold_rows)) if i in idx_set]
                test_rows = [hold_rows[i] for i in range(len(hold_rows)) if i not in idx_set]

                cal = calibrate_intercept(slopes, cal_rows, response, sigma_log=sigma_log)
                preds, lowers, uppers, actuals = [], [], [], []
                for row in test_rows:
                    out = predict_with_interval(
                        slopes, cal["intercept"], ap=row["ap"], ae=row["ae"], sigma_log=sigma_log, k_cal=k
                    )
                    preds.append(out["pred"])
                    lowers.append(out["lower"])
                    uppers.append(out["upper"])
                    actuals.append(row[response])
                preds_a, lowers_a, uppers_a, actuals_a = map(np.array, (preds, lowers, uppers, actuals))
                r2_tr, r2_hd, mae = _r2_and_mae(preds_a, actuals_a, train_mean)
                hier_r2_tr.append(r2_tr)
                hier_r2_hd.append(r2_hd)
                hier_mae.append(mae)
                cov_95.append(float(np.mean((actuals_a >= lowers_a) & (actuals_a <= uppers_a))))

                if k >= 4:
                    scratch_model = _fit_scratch(cal_rows, response)
                    x_test = np.array([_log_features(row, None) for row in test_rows])
                    s_preds = np.exp(np.clip(ridge_predict(scratch_model, x_test), -10.0, 15.0))
                    _, s_r2_hd, s_mae = _r2_and_mae(s_preds, actuals_a, train_mean)
                    scratch_r2_hd.append(s_r2_hd)
                    scratch_mae.append(s_mae)

        entry = {
            "hier_r2_vs_train_mean": float(np.mean(hier_r2_tr)),
            "hier_r2_vs_hold_mean": float(np.mean(hier_r2_hd)),
            "hier_mae_mean": float(np.mean(hier_mae)),
            "coverage_95": float(np.mean(cov_95)),
            "trials": len(hier_mae),
        }
        if scratch_r2_hd:
            entry["scratch_r2_vs_hold_mean"] = float(np.mean(scratch_r2_hd))
            entry["scratch_mae_mean"] = float(np.mean(scratch_mae))
        learning_curve[str(k)] = entry

    return {"response": response, "learning_curve": learning_curve}


def _rankdata(values: np.ndarray) -> np.ndarray:
    """平均秩（用于 Spearman 相关系数，纯 numpy）。"""
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=float)
    sorted_vals = values[order]
    i = 0
    while i < len(values):
        j = i
        while j + 1 < len(values) and sorted_vals[j + 1] == sorted_vals[i]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        ranks[order[i : j + 1]] = avg_rank
        i = j + 1
    return ranks


def _pearson(x: np.ndarray, y: np.ndarray) -> float:
    xc = x - x.mean()
    yc = y - y.mean()
    denom = float(math.sqrt(float((xc * xc).sum()) * float((yc * yc).sum())))
    return float((xc * yc).sum() / denom) if denom > 1e-12 else 0.0


def evaluate_wear_drift(samples: list[dict], response: str) -> dict:
    """用联合回归检验控制 ap/ae 后的净时间漂移，并对比组内 CV 精度变化.

    注意：JUST_CAS 按行优先排列 (ap, ae 从大到小)，index 与 ap/ae 高度负相关。
    若只做两步残差检验，线性漂移会被 b_ap/b_ae 吸收；必须联合拟合
    ``log y = a_g + b_ap·log ap + b_ae·log ae + c·index`` 才能识别净漂移。
    """
    groups = sorted({row["group"] for row in samples})
    slopes_base = _fit_slopes(samples, response, reference_groups=groups)
    ordered = sorted(samples, key=lambda r: (r["group"], int(r["index"])))

    # 联合 OLS（极小正则 1e-8 防止病态，避免正则压缩掩盖斜率变化）
    x_joint = np.array([
        [math.log(r["ap"]), math.log(r["ae"]), float(r["index"])]
        + [1.0 if r["group"] == g else 0.0 for g in groups[1:]]
        for r in ordered
    ])
    y_joint = np.log(np.array([r[response] for r in ordered]))
    joint_model = ridge_fit(x_joint, y_joint, lam=1e-8)
    joint_w = joint_model["weights"] / joint_model["x_scale"]
    b_ap_adj, b_ae_adj, c_step = float(joint_w[0]), float(joint_w[1]), float(joint_w[2])

    # 逐工况联合斜率（每组 25 个样本）
    per_group_stats = {}
    for group in groups:
        g_rows = [r for r in ordered if r["group"] == group]
        xg = np.array([[math.log(r["ap"]), math.log(r["ae"]), float(r["index"])] for r in g_rows])
        yg = np.log(np.array([r[response] for r in g_rows]))
        mg = ridge_fit(xg, yg, lam=1e-8)
        wg = mg["weights"] / mg["x_scale"]
        pred_g = ridge_predict(mg, xg)
        res_g = yg - pred_g
        c_g = float(wg[2])
        per_group_stats[group] = {
            "c_per_step": c_g,
            "pct_drift_25_steps": float((math.exp(c_g * 24.0) - 1.0) * 100.0),
            "residual_std": float(res_g.std()),
        }

    # 对比加入组内 index 线性项前后的留一组合 R²（合并口径）
    preds_base, preds_drift, actuals = [], [], []
    for group in groups:
        g_rows = [r for r in ordered if r["group"] == group]
        combos = sorted({(r["ap"], r["ae"]) for r in g_rows})
        for combo in combos:
            tr = [r for r in g_rows if (r["ap"], r["ae"]) != combo]
            te = [r for r in g_rows if (r["ap"], r["ae"]) == combo]
            x_base = np.array([[math.log(r["ap"]), math.log(r["ae"])] for r in tr])
            x_drift = np.array([[math.log(r["ap"]), math.log(r["ae"]), float(r["index"])] for r in tr])
            y_tr = np.log(np.array([r[response] for r in tr]))
            m_base = ridge_fit(x_base, y_tr, _select_lambda(x_base, y_tr))
            m_drift = ridge_fit(x_drift, y_tr, _select_lambda(x_drift, y_tr))
            for r in te:
                preds_base.append(float(math.exp(ridge_predict(m_base, np.array([[math.log(r["ap"]), math.log(r["ae"])]]))[0])))
                preds_drift.append(float(math.exp(ridge_predict(m_drift, np.array([[math.log(r["ap"]), math.log(r["ae"]), float(r["index"])]]))[0])))
                actuals.append(float(r[response]))

    act_arr = np.array(actuals)
    pb_arr, pd_arr = np.array(preds_base), np.array(preds_drift)
    sst = float(((act_arr - act_arr.mean()) ** 2).sum())
    r2_base = 1.0 - float(((pb_arr - act_arr) ** 2).sum()) / sst
    r2_drift = 1.0 - float(((pd_arr - act_arr) ** 2).sum()) / sst

    return {
        "response": response,
        "joint_model": {
            "c_per_step": c_step,
            "pct_drift_25_steps": float((math.exp(c_step * 24.0) - 1.0) * 100.0),
            "b_ap_base": slopes_base["b_ap"],
            "b_ap_adjusted": b_ap_adj,
            "b_ae_base": slopes_base["b_ae"],
            "b_ae_adjusted": b_ae_adj,
        },
        "per_group": per_group_stats,
        "within_cv_comparison": {
            "r2_base": r2_base,
            "r2_with_index": r2_drift,
            "mae_base": float(np.abs(pb_arr - act_arr).mean()),
            "mae_with_index": float(np.abs(pd_arr - act_arr).mean()),
        },
    }


def run(samples_path: Path, out_path: Path, *, repeats: int = 50, seed: int = 42) -> dict:
    if out_path.exists():
        raise FileExistsError("输出已存在，请使用新路径")
    payload = json.loads(samples_path.read_text(encoding="utf-8"))
    samples = payload["samples"]
    report = {
        "source": {"samples_path": str(samples_path.resolve()), "n_samples": len(samples)},
        "few_shot_calibration": {
            resp: evaluate_few_shot_calibration(samples, resp, repeats=repeats, seed=seed) for resp in RESPONSES
        },
        "wear_drift_check": {
            resp: evaluate_wear_drift(samples, resp) for resp in RESPONSES
        },
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        report = run(args.samples, args.out, repeats=args.repeats, seed=args.seed)
    except (ValueError, OSError, KeyError) as exc:
        print(f"[calibration_and_drift failed] {exc}", file=sys.stderr)
        return 1
    for resp in RESPONSES:
        lc = report["few_shot_calibration"][resp]["learning_curve"]
        print(f"[{resp}] k=0 R2(hold)={lc['0']['hier_r2_vs_hold_mean']:+.3f} MAE={lc['0']['hier_mae_mean']:.2f} | "
              f"k=1 R2={lc['1']['hier_r2_vs_hold_mean']:+.3f} MAE={lc['1']['hier_mae_mean']:.2f} cov95={lc['1']['coverage_95']:.2f} | "
              f"k=3 R2={lc['3']['hier_r2_vs_hold_mean']:+.3f} MAE={lc['3']['hier_mae_mean']:.2f} cov95={lc['3']['coverage_95']:.2f}")
        wd = report["wear_drift_check"][resp]
        jm = wd["joint_model"]
        cv = wd["within_cv_comparison"]
        print(f"  [drift] c_step={jm['c_per_step']:+.5f} 25步净漂移={jm['pct_drift_25_steps']:+.1f}% "
              f"b_ap:{jm['b_ap_base']:.3f}->{jm['b_ap_adjusted']:.3f} | CV R2 {cv['r2_base']:+.4f}->{cv['r2_with_index']:+.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
