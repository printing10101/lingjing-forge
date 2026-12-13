"""基于齿频阶次解调与贝叶斯截距同构迁移的无测力计跨工况切削力响应面预测.

核心创新结构
------------
1. **齿频阶次解调空间（TPF Order Space）**：
   使用 ``vib_tpf_1to3``、``noise_tpf_1to3`` 等与主轴齿通过频率同步的窄带强迫分量，
   剥离高速旋转下的宽带结构共振与空载背景噪声。
2. **分层截距同构迁移（Hierarchical Intercept-Isomorphic Transfer）**：
   在源工况（含测力计 + 廉价传感器）分别识别力与各传感器的组内幂律斜率
   ``(b_ap, b_ae)``，剥离各自对切削几何参数的依赖后对齐至工况截距空间，利用跨材料、
   跨转速、跨进给下守恒的截距传递差 ``delta_j = a_F - a_Sj`` 反演未知工况力截距。
3. **双方差分解的贝叶斯逆方差融合（Bayesian Inverse-Variance Fusion）**：
   将每路传感器的不确定性显式分解为跨工况传递失配方差 ``var_cross`` 与组内测量
   方差 ``var_within / k``，在截距空间进行闭式逆方差加权融合并输出校准预测区间。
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
from wm_param_predictor import _fit_slopes, _intercepts  # noqa: E402

TARGETS = ("force_rms", "force_mean", "force_p95")
K_CURVE = (1, 2, 3, 5, 10)


def fit_zero_dyno_transfer_model(
    train_rows: list[dict],
    target_col: str,
    sensor_cols: tuple[str, ...],
) -> dict:
    """在带测力计的源工况上拟合目标斜率与各廉价传感器的跨模态截距传递参数。"""
    if not train_rows or not sensor_cols:
        raise ValueError("训练样本与传感器通道均不能为空")
    ref_groups = sorted({row["group"] for row in train_rows})
    if len(ref_groups) < 2:
        raise ValueError("至少需要 2 个源工况以估计跨工况传递方差")

    slopes_target = _fit_slopes(train_rows, target_col, reference_groups=ref_groups)
    a_target_tr, a_target_pop = _intercepts(train_rows, target_col, slopes_target)
    res_target = [
        math.log(row[target_col])
        - (a_target_tr[row["group"]] + slopes_target["b_ap"] * math.log(row["ap"]) + slopes_target["b_ae"] * math.log(row["ae"]))
        for row in train_rows
    ]
    dof_target = max(len(res_target) - len(ref_groups) - 2, 1)
    sigma_target_log = math.sqrt(sum(r * r for r in res_target) / dof_target)

    sensor_models = {}
    for col in sensor_cols:
        sl_s = _fit_slopes(train_rows, col, reference_groups=ref_groups)
        a_s_tr, _ = _intercepts(train_rows, col, sl_s)
        diffs = [a_target_tr[grp] - a_s_tr[grp] for grp in ref_groups]
        delta = float(np.mean(diffs))
        var_cross = float(np.var(diffs, ddof=1))
        res_s = [
            math.log(row[col])
            - (a_s_tr[row["group"]] + sl_s["b_ap"] * math.log(row["ap"]) + sl_s["b_ae"] * math.log(row["ae"]))
            for row in train_rows
        ]
        dof_s = max(len(res_s) - len(ref_groups) - 2, 1)
        var_within = sum(r * r for r in res_s) / dof_s
        sensor_models[col] = {
            "slopes": sl_s,
            "delta": delta,
            "var_cross": var_cross,
            "var_within": float(var_within),
        }

    return {
        "target_col": target_col,
        "sensor_cols": list(sensor_cols),
        "target_slopes": slopes_target,
        "target_pop_intercept": a_target_pop,
        "sigma_target_log": sigma_target_log,
        "sensor_models": sensor_models,
    }


def calibrate_zero_dyno_intercept(model: dict, cal_rows: list[dict]) -> dict:
    """仅用目标工况的 k 条无测力计传感器样本，贝叶斯融合反演目标工况力截距。"""
    if not cal_rows:
        raise ValueError("校准样本不能为空")
    k_eff = len(cal_rows)
    sensor_cols = model["sensor_cols"]
    sensor_models = model["sensor_models"]

    precisions = []
    estimates = []
    per_sensor_est = {}
    for col in sensor_cols:
        sm = sensor_models[col]
        sl_s = sm["slopes"]
        vals = []
        for row in cal_rows:
            if row[col] <= 0 or row["ap"] <= 0 or row["ae"] <= 0:
                raise ValueError(f"传感器或工艺参数非正: col={col}")
            vals.append(math.log(row[col]) - sl_s["b_ap"] * math.log(row["ap"]) - sl_s["b_ae"] * math.log(row["ae"]))
        a_s_new = float(np.mean(vals))
        est_target = a_s_new + sm["delta"]
        var_total = sm["var_cross"] + sm["var_within"] / k_eff
        prec = 1.0 / max(var_total, 1e-8)
        precisions.append(prec)
        estimates.append(est_target)
        per_sensor_est[col] = {"a_sensor": a_s_new, "a_target_implied": est_target, "var_total": float(var_total)}

    total_prec = sum(precisions)
    a_fused = sum(p * e for p, e in zip(precisions, estimates)) / total_prec
    weights = {col: float(p / total_prec) for col, p in zip(sensor_cols, precisions)}
    sigma_pred_log = math.sqrt(model["sigma_target_log"] ** 2 + 1.0 / total_prec)
    return {
        "intercept": float(a_fused),
        "sigma_pred_log": float(sigma_pred_log),
        "k": k_eff,
        "weights": weights,
        "per_sensor": per_sensor_est,
    }


def predict_zero_dyno(model: dict, calibrated: dict, *, ap: float, ae: float, z: float = 1.96) -> dict:
    """用反演得到的截距与迁移斜率在全 (ap, ae) 参数平面进行力预测与区间估计。"""
    if ap <= 0 or ae <= 0:
        raise ValueError("ap/ae 必须为正")
    sl = model["target_slopes"]
    mu = calibrated["intercept"] + sl["b_ap"] * math.log(ap) + sl["b_ae"] * math.log(ae)
    half = z * calibrated["sigma_pred_log"]
    return {
        "pred": float(math.exp(mu)),
        "lower": float(math.exp(mu - half)),
        "upper": float(math.exp(mu + half)),
    }


def _metrics(preds: np.ndarray, actuals: np.ndarray, train_mean: float, lowers: np.ndarray | None = None, uppers: np.ndarray | None = None) -> dict:
    sse = float(((preds - actuals) ** 2).mean())
    r2_vs_train = 1.0 - sse / max(float(((actuals - train_mean) ** 2).mean()), 1e-12)
    r2_vs_hold = 1.0 - sse / max(float(((actuals - actuals.mean()) ** 2).mean()), 1e-12)
    mae = float(np.abs(preds - actuals).mean())
    out = {"r2_vs_train_mean": r2_vs_train, "r2_vs_hold_mean": r2_vs_hold, "mae": mae}
    if lowers is not None and uppers is not None:
        out["coverage_95"] = float(np.mean((actuals >= lowers) & (actuals <= uppers)))
    return out


def _evaluate_method(
    samples: list[dict],
    target_col: str,
    sensor_cols: tuple[str, ...],
    *,
    k_cal: int | None,
    repeats: int,
    seed: int,
) -> dict:
    groups = sorted({row["group"] for row in samples})
    rng = np.random.default_rng(seed)
    fold_metrics = []
    per_group = {}
    for g in groups:
        tr = [r for r in samples if r["group"] != g]
        te = [r for r in samples if r["group"] == g]
        model = fit_zero_dyno_transfer_model(tr, target_col, sensor_cols)
        train_mean = float(np.mean([r[target_col] for r in tr]))
        if k_cal is None:
            cal = calibrate_zero_dyno_intercept(model, te)
            outs = [predict_zero_dyno(model, cal, ap=r["ap"], ae=r["ae"]) for r in te]
            preds = np.array([o["pred"] for o in outs])
            lows = np.array([o["lower"] for o in outs])
            ups = np.array([o["upper"] for o in outs])
            y_all = np.array([r[target_col] for r in te])
            m = _metrics(preds, y_all, train_mean, lows, ups)
            m["weights"] = cal["weights"]
            fold_metrics.append(m)
            per_group[g] = m
        else:
            trial_m = []
            for _ in range(repeats):
                idx = set(rng.choice(len(te), size=k_cal, replace=False).tolist())
                cal_rows = [te[i] for i in range(len(te)) if i in idx]
                eval_rows = [te[i] for i in range(len(te)) if i not in idx]
                cal = calibrate_zero_dyno_intercept(model, cal_rows)
                outs = [predict_zero_dyno(model, cal, ap=r["ap"], ae=r["ae"]) for r in eval_rows]
                preds = np.array([o["pred"] for o in outs])
                lows = np.array([o["lower"] for o in outs])
                ups = np.array([o["upper"] for o in outs])
                y_e = np.array([r[target_col] for r in eval_rows])
                trial_m.append(_metrics(preds, y_e, train_mean, lows, ups))
            agg = {
                key: float(np.mean([x[key] for x in trial_m]))
                for key in ("r2_vs_train_mean", "r2_vs_hold_mean", "mae", "coverage_95")
            }
            fold_metrics.append(agg)
            per_group[g] = agg
    return {
        "r2_vs_train_mean": float(np.mean([m["r2_vs_train_mean"] for m in fold_metrics])),
        "r2_vs_hold_mean": float(np.mean([m["r2_vs_hold_mean"] for m in fold_metrics])),
        "mae": float(np.mean([m["mae"] for m in fold_metrics])),
        "coverage_95": float(np.mean([m["coverage_95"] for m in fold_metrics])),
        "per_group": per_group,
    }


def _evaluate_blackbox_ridge(samples: list[dict], target_col: str, feature_cols: tuple[str, ...]) -> dict:
    groups = sorted({row["group"] for row in samples})

    def feat(row: dict) -> list[float]:
        return [math.log(max(float(row[c]), 1e-8)) for c in feature_cols]

    fold_metrics = []
    per_group = {}
    for g in groups:
        tr = [r for r in samples if r["group"] != g]
        te = [r for r in samples if r["group"] == g]
        x_tr = np.array([feat(r) for r in tr])
        y_tr = np.log(np.array([r[target_col] for r in tr]))
        best_lam, best_mse = 1e-2, float("inf")
        for lam in (1e-3, 1e-2, 1e-1, 1.0, 10.0):
            errs = []
            for hg in sorted({r["group"] for r in tr}):
                itr = np.array([feat(r) for r in tr if r["group"] != hg])
                iy = np.log(np.array([r[target_col] for r in tr if r["group"] != hg]))
                ite = np.array([feat(r) for r in tr if r["group"] == hg])
                iyt = np.log(np.array([r[target_col] for r in tr if r["group"] == hg]))
                m = ridge_fit(itr, iy, lam)
                errs.append(float(np.mean((ridge_predict(m, ite) - iyt) ** 2)))
            mse = float(np.mean(errs))
            if mse < best_mse:
                best_lam, best_mse = lam, mse
        m = ridge_fit(x_tr, y_tr, best_lam)
        preds = np.exp(np.clip(ridge_predict(m, np.array([feat(r) for r in te])), -5.0, 10.0))
        y_te = np.array([r[target_col] for r in te])
        train_mean = float(np.mean([r[target_col] for r in tr]))
        met = _metrics(preds, y_te, train_mean)
        fold_metrics.append(met)
        per_group[g] = met
    return {
        "r2_vs_train_mean": float(np.mean([m["r2_vs_train_mean"] for m in fold_metrics])),
        "r2_vs_hold_mean": float(np.mean([m["r2_vs_hold_mean"] for m in fold_metrics])),
        "mae": float(np.mean([m["mae"] for m in fold_metrics])),
        "per_group": per_group,
    }


def run_benchmark(samples_path: Path, out_path: Path, *, repeats: int = 50, seed: int = 42) -> dict:
    if out_path.exists():
        raise FileExistsError("输出已存在，请使用新路径")
    payload = json.loads(samples_path.read_text(encoding="utf-8"))
    samples = payload["samples"]

    results = {}
    for target in TARGETS:
        # 学习曲线 (k=1,2,3,5,10,all)
        lc = {}
        for k in K_CURVE:
            lc[str(k)] = _evaluate_method(samples, target, ("vib_tpf_1to3", "noise_tpf_1to3"), k_cal=k, repeats=repeats, seed=seed)
        lc["all"] = _evaluate_method(samples, target, ("vib_tpf_1to3", "noise_tpf_1to3"), k_cal=None, repeats=repeats, seed=seed)

        results[target] = {
            "baselines": {
                "isomorphic_raw_vib_rms_all": _evaluate_method(samples, target, ("vibration_rms",), k_cal=None, repeats=repeats, seed=seed),
                "isomorphic_raw_noise_rms_all": _evaluate_method(samples, target, ("noise_rms",), k_cal=None, repeats=repeats, seed=seed),
                "blackbox_ridge_raw_rms_all": _evaluate_blackbox_ridge(samples, target, ("ap", "ae", "vibration_rms", "noise_rms")),
                "blackbox_ridge_tpf_all": _evaluate_blackbox_ridge(samples, target, ("ap", "ae", "vib_tpf_1to3", "noise_tpf_1to3")),
                "blackbox_ridge_tpf_with_proc_all": _evaluate_blackbox_ridge(samples, target, ("ap", "ae", "vib_tpf_1to3", "noise_tpf_1to3", "speed", "feed")),
            },
            "ablations": {
                "single_tpf_vib_all": _evaluate_method(samples, target, ("vib_tpf_1to3",), k_cal=None, repeats=repeats, seed=seed),
                "single_tpf_noise_all": _evaluate_method(samples, target, ("noise_tpf_1to3",), k_cal=None, repeats=repeats, seed=seed),
                "bayes_tpf_vib_plus_noise_rms_all": _evaluate_method(samples, target, ("vib_tpf_1to3", "noise_rms"), k_cal=None, repeats=repeats, seed=seed),
                "bayes_tpf_vib_plus_noise_rms_k3": _evaluate_method(samples, target, ("vib_tpf_1to3", "noise_rms"), k_cal=3, repeats=repeats, seed=seed),
            },
            "ours_tpf_bayes_curve": lc,
        }

    report = {
        "source": {"samples_path": str(samples_path.resolve()), "n_samples": len(samples)},
        "targets": results,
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
        report = run_benchmark(args.samples, args.out, repeats=args.repeats, seed=args.seed)
    except (ValueError, OSError, KeyError) as exc:
        print(f"[zero_dyno failed] {exc}", file=sys.stderr)
        return 1
    for target in TARGETS:
        entry = report["targets"][target]
        raw_v = entry["baselines"]["isomorphic_raw_vib_rms_all"]
        bb = entry["baselines"]["blackbox_ridge_tpf_all"]
        k3 = entry["ours_tpf_bayes_curve"]["3"]
        kall = entry["ours_tpf_bayes_curve"]["all"]
        print(
            f"[{target}] RawVib={raw_v['mae']:.2f}N(R2={raw_v['r2_vs_hold_mean']:+.2f}) | "
            f"BB-TPF={bb['mae']:.2f}N(R2={bb['r2_vs_hold_mean']:+.2f}) | "
            f"Ours(k=3)={k3['mae']:.2f}N(R2={k3['r2_vs_hold_mean']:+.2f},cov={k3['coverage_95']:.2f}) | "
            f"Ours(all)={kall['mae']:.2f}N(R2={kall['r2_vs_hold_mean']:+.2f},cov={kall['coverage_95']:.2f})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
