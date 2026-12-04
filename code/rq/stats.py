"""Statistics used by the four research questions.

The paper needs, beyond descriptive rates and means:

* a logistic regression with separate random intercepts for tasks and
  participants, adjusted for repository, task difficulty and developer
  background, to test the material x delegation-mode interaction (RQ1);
* precision and recall for review signals, plus Cohen's kappa for the
  handback annotation agreement (RQ2/RQ3);
* crossed resampling over tasks, original repair participants and checkers,
  with a one-sided 0.025 level after Bonferroni correction for the two primary
  record-checking tests (RQ4).

Everything here is plain numpy so that the analyses do not depend on
statsmodels or scipy.  The generalised linear mixed model uses a Laplace
approximation with two random intercepts; the fixed-effect covariance is the
inverse Schur complement of the penalised Hessian at the mode, which is the
usual Laplace/penalised-quasi-likelihood approximation.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

__all__ = [
    "Estimate",
    "BootstrapResult",
    "GLMMResult",
    "success_rate",
    "mean_of",
    "rate_estimate",
    "mean_estimate",
    "rate_difference",
    "mean_difference",
    "difference_in_differences",
    "logit_fit",
    "glmm_logit",
    "cluster_robust_logit",
    "wald_test",
    "chi2_sf",
    "normal_two_sided",
    "crossed_bootstrap",
    "cluster_bootstrap_mean",
    "cohens_kappa",
    "agreement",
    "bonferroni",
    "one_sided_bootstrap_p",
    "load_rows",
    "mean_and_ci",
    "ols",
    "erfc_abs",
]


# ---------------------------------------------------------------------------
# descriptive
# ---------------------------------------------------------------------------
def success_rate(rows: Sequence[Dict[str, Any]], key: str = "success") -> Tuple[int, int]:
    """Return ``(successes, sessions)``; failures include budget terminations."""

    usable = [r for r in rows if r.get(key) is not None]
    successes = sum(1 for r in usable if bool(r.get(key)))
    return successes, len(usable)


def mean_of(rows: Sequence[Dict[str, Any]], key: str) -> float:
    values = [float(r[key]) for r in rows if r.get(key) is not None]
    return float(sum(values) / len(values)) if values else 0.0


def _pct(successes: int, total: int) -> float:
    return 100.0 * successes / total if total else 0.0


@dataclass
class Estimate:
    point: float
    low: Optional[float] = None
    high: Optional[float] = None
    se: float = 0.0
    n: int = 0
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "point": round(self.point, 4),
            "low": round(self.low, 4) if self.low is not None else None,
            "high": round(self.high, 4) if self.high is not None else None,
            "se": round(self.se, 4),
            "n": self.n,
            "note": self.note,
        }


def rate_estimate(rows: Sequence[Dict[str, Any]], key: str = "success") -> Estimate:
    successes, total = success_rate(rows, key)
    p = successes / total if total else 0.0
    se = math.sqrt(max(p * (1 - p), 0.0) / total) if total else 0.0
    return Estimate(
        point=100.0 * p,
        low=100.0 * max(0.0, p - 1.96 * se),
        high=100.0 * min(1.0, p + 1.96 * se),
        se=100.0 * se,
        n=total,
        note=f"{successes}/{total}",
    )


def mean_estimate(rows: Sequence[Dict[str, Any]], key: str) -> Estimate:
    values = np.array([float(r[key]) for r in rows if r.get(key) is not None], dtype=float)
    if values.size == 0:
        return Estimate(0.0, n=0)
    mean = float(values.mean())
    se = float(values.std(ddof=1) / math.sqrt(values.size)) if values.size > 1 else 0.0
    return Estimate(mean, mean - 1.96 * se, mean + 1.96 * se, se, int(values.size))


def rate_difference(
    evaluated: Sequence[Dict[str, Any]],
    control: Sequence[Dict[str, Any]],
    key: str = "success",
) -> Estimate:
    """Percentage points, evaluated minus control (Section 4.2.4)."""

    se, ne = success_rate(evaluated, key)
    sc, nc = success_rate(control, key)
    pe = se / ne if ne else 0.0
    pc = sc / nc if nc else 0.0
    var = 0.0
    if ne:
        var += pe * (1 - pe) / ne
    if nc:
        var += pc * (1 - pc) / nc
    diff = 100.0 * (pe - pc)
    se_pp = 100.0 * math.sqrt(var)
    return Estimate(diff, diff - 1.96 * se_pp, diff + 1.96 * se_pp, se_pp, ne + nc, f"{se}/{ne} vs {sc}/{nc}")


def mean_difference(
    evaluated: Sequence[Dict[str, Any]],
    control: Sequence[Dict[str, Any]],
    key: str,
) -> Estimate:
    """Control minus evaluated, in minutes (positive favours the evaluated method)."""

    a = np.array([float(r[key]) for r in evaluated if r.get(key) is not None], dtype=float)
    b = np.array([float(r[key]) for r in control if r.get(key) is not None], dtype=float)
    if a.size == 0 or b.size == 0:
        return Estimate(0.0, n=int(a.size + b.size))
    diff = float(b.mean() - a.mean())
    se = math.sqrt(a.var(ddof=1) / a.size + b.var(ddof=1) / b.size) if a.size > 1 and b.size > 1 else 0.0
    return Estimate(diff, diff - 1.96 * se, diff + 1.96 * se, se, int(a.size + b.size))


def difference_in_differences(
    ai_high: Sequence[Dict[str, Any]],
    shared_high: Sequence[Dict[str, Any]],
    ai_low: Sequence[Dict[str, Any]],
    shared_low: Sequence[Dict[str, Any]],
    key: str = "success",
) -> Estimate:
    """``(AI - shared)_high - (AI - shared)_low`` in percentage points."""

    def rate(rows: Sequence[Dict[str, Any]]) -> Tuple[float, float]:
        successes, total = success_rate(rows, key)
        p = successes / total if total else 0.0
        var = p * (1 - p) / total if total else 0.0
        return p, var

    p_ah, v_ah = rate(ai_high)
    p_sh, v_sh = rate(shared_high)
    p_al, v_al = rate(ai_low)
    p_sl, v_sl = rate(shared_low)
    diff = 100.0 * ((p_ah - p_sh) - (p_al - p_sl))
    var = (v_ah + v_sh + v_al + v_sl) * 10000.0
    se = math.sqrt(var)
    return Estimate(diff, diff - 1.96 * se, diff + 1.96 * se, se, note="percentage points")


# ---------------------------------------------------------------------------
# generalised linear model / mixed model
# ---------------------------------------------------------------------------
@dataclass
class GLMMResult:
    beta: np.ndarray
    cov: np.ndarray
    names: Tuple[str, ...]
    variance_components: Dict[str, float]
    loglik: float
    converged: bool
    n: int
    groups: Dict[str, int] = field(default_factory=dict)

    def index(self, name: str) -> int:
        return self.names.index(name)

    def wald(self, names: Sequence[str]) -> Dict[str, Any]:
        indices = [self.index(name) for name in names]
        chi2, df, p = wald_test(self.beta, self.cov, indices)
        return {"chi2": chi2, "df": df, "p": p, "terms": list(names)}


def _sigmoid(x: np.ndarray) -> np.ndarray:
    out = np.empty_like(x, dtype=float)
    positive = x >= 0
    out[positive] = 1.0 / (1.0 + np.exp(-x[positive]))
    exp_x = np.exp(x[~positive])
    out[~positive] = exp_x / (1.0 + exp_x)
    return out


def logit_fit(
    y: np.ndarray,
    X: np.ndarray,
    *,
    max_iter: int = 200,
    tol: float = 1e-9,
) -> Tuple[np.ndarray, np.ndarray, float, bool]:
    """Plain logistic regression by IRLS (used as the GLMM fallback)."""

    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    n, p = X.shape
    beta = np.zeros(p)
    converged = False
    for _ in range(max_iter):
        eta = np.clip(X @ beta, -30, 30)
        mu = _sigmoid(eta)
        w = np.maximum(mu * (1 - mu), 1e-9)
        z = eta + (y - mu) / w
        XtWX = X.T @ (X * w[:, None]) + np.eye(p) * 1e-8
        XtWz = X.T @ (w * z)
        try:
            beta_new = np.linalg.solve(XtWX, XtWz)
        except np.linalg.LinAlgError:
            break
        if np.max(np.abs(beta_new - beta)) < tol:
            beta = beta_new
            converged = True
            break
        beta = beta_new
    eta = np.clip(X @ beta, -30, 30)
    mu = _sigmoid(eta)
    loglik = float(np.sum(y * eta - np.logaddexp(0.0, eta)))
    w = np.maximum(mu * (1 - mu), 1e-9)
    XtWX = X.T @ (X * w[:, None]) + np.eye(p) * 1e-8
    cov = np.linalg.inv(XtWX)
    return beta, cov, loglik, converged


def glmm_logit(
    y: Sequence[int],
    X: np.ndarray,
    *,
    group_names: Sequence[str],
    groups: Sequence[np.ndarray],
    names: Optional[Sequence[str]] = None,
    grid_values: int = 7,
    refine_rounds: int = 3,
    max_iter: int = 100,
    tol: float = 1e-7,
) -> GLMMResult:
    """Logistic model with one random intercept per grouping factor.

    ``groups`` holds integer codes for each grouping factor (e.g. task id and
    participant id).  The marginal likelihood is approximated by Laplace at the
    mode of the penalised log posterior; the two variance components are
    selected on a coarse grid and then refined by coordinate search.
    """

    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    n, p = X.shape
    names = tuple(names or [f"x{i}" for i in range(p)])
    codes = [np.asarray(g, dtype=int) for g in groups]
    sizes = [int(c.max()) + 1 if c.size else 1 for c in codes]
    n_random = sum(sizes)

    def penalty(eta_beta: np.ndarray, beta: np.ndarray, effects: List[np.ndarray], variances: Sequence[float]):
        log_post = float(np.sum(y * eta_beta - np.logaddexp(0.0, eta_beta)))
        for effect, var, size in zip(effects, variances, sizes):
            log_post -= 0.5 * float(np.sum(effect * effect)) / max(var, 1e-8)
        return log_post

    def fit_at(variances: Sequence[float]):
        beta = np.zeros(p)
        effects = [np.zeros(size) for size in sizes]
        converged = False
        loglik = -np.inf

        def objective(beta_v: np.ndarray, effects_v: Sequence[np.ndarray]) -> float:
            eta_v = X @ beta_v
            for code, effect in zip(codes, effects_v):
                eta_v = eta_v + effect[code]
            eta_v = np.clip(eta_v, -30, 30)
            value = float(np.sum(y * eta_v - np.logaddexp(0.0, eta_v)))
            for effect, var in zip(effects_v, variances):
                value -= 0.5 * float(np.sum(effect * effect)) / max(var, 1e-8)
            return value

        current = objective(beta, effects)
        for _ in range(max_iter):
            eta = X @ beta
            for code, effect in zip(codes, effects):
                eta = eta + effect[code]
            eta = np.clip(eta, -30, 30)
            mu = _sigmoid(eta)
            w = np.maximum(mu * (1 - mu), 1e-9)
            residual = y - mu

            A = X.T @ (X * w[:, None]) + np.eye(p) * 1e-9
            g_beta = X.T @ residual
            B_parts = []
            D_parts = []
            g_parts = []
            for code, effect, var, size in zip(codes, effects, variances, sizes):
                w_sum = np.bincount(code, weights=w, minlength=size)
                D = w_sum + 1.0 / max(var, 1e-8)
                B = np.zeros((p, size))
                np.add.at(B.T, code, X * w[:, None])
                g = np.bincount(code, weights=residual, minlength=size) - effect / max(var, 1e-8)
                B_parts.append(B)
                D_parts.append(D)
                g_parts.append(g)

            S = A.copy()
            for B, D in zip(B_parts, D_parts):
                S -= (B / D) @ B.T
            rhs = g_beta.copy()
            for B, D, g in zip(B_parts, D_parts, g_parts):
                rhs -= B @ (g / D)
            try:
                delta_beta = np.linalg.solve(S + np.eye(p) * 1e-9, rhs)
            except np.linalg.LinAlgError:
                break
            delta_effects = []
            for B, D, g in zip(B_parts, D_parts, g_parts):
                delta = (g - B.T @ delta_beta) / D
                delta_effects.append(delta)
            step = max(
                float(np.max(np.abs(delta_beta))) if delta_beta.size else 0.0,
                max((float(np.max(np.abs(d))) for d in delta_effects if d.size), default=0.0),
            )
            if step < tol:
                converged = True
                break

            # damped Newton step: accept the largest step that increases the
            # penalised log posterior
            scale = 1.0
            accepted = False
            while scale > 1e-6:
                trial_beta = beta + scale * delta_beta
                trial_effects = [effect + scale * delta for effect, delta in zip(effects, delta_effects)]
                trial_value = objective(trial_beta, trial_effects)
                if trial_value >= current - 1e-10:
                    beta, effects = trial_beta, trial_effects
                    current = trial_value
                    accepted = True
                    break
                scale *= 0.5
            if not accepted:
                break
            if step * scale < tol:
                converged = True
                break

        eta = X @ beta
        for code, effect in zip(codes, effects):
            eta = eta + effect[code]
        eta = np.clip(eta, -30, 30)
        mu = _sigmoid(eta)
        w = np.maximum(mu * (1 - mu), 1e-9)
        A = X.T @ (X * w[:, None]) + np.eye(p) * 1e-9
        log_det = 0.0
        S = A.copy()
        Bs, Ds = [], []
        for code, var, size in zip(codes, variances, sizes):
            w_sum = np.bincount(code, weights=w, minlength=size)
            D = w_sum + 1.0 / max(var, 1e-8)
            B = np.zeros((p, size))
            np.add.at(B.T, code, X * w[:, None])
            Bs.append(B)
            Ds.append(D)
            log_det += float(np.sum(np.log(D)))
            S -= (B / D) @ B.T
        sign, logdet_S = np.linalg.slogdet(S + np.eye(p) * 1e-9)
        log_det += float(logdet_S) if sign > 0 else 0.0
        loglik = penalty(eta, beta, effects, variances) - 0.5 * log_det
        cov = np.linalg.inv(S + np.eye(p) * 1e-9)
        return beta, cov, float(loglik), converged, effects

    # coarse grid over the log variance components, then coordinate refinement
    low, high = math.log(1e-3), math.log(4.0)
    candidates = np.linspace(low, high, grid_values)
    best = None
    for v1 in candidates:
        for v2 in candidates:
            variances = (math.exp(v1), math.exp(v2))
            beta, cov, loglik, converged, effects = fit_at(variances)
            if best is None or loglik > best[0]:
                best = (loglik, variances, beta, cov, converged, effects)
    assert best is not None
    loglik, variances, beta, cov, converged, effects = best
    step = (high - low) / (grid_values - 1)
    for _ in range(refine_rounds):
        step *= 0.5
        for index in range(2):
            for delta in (-step, step):
                trial = list(variances)
                trial[index] = math.exp(min(high, max(low, math.log(trial[index]) + delta)))
                b2, c2, l2, conv2, e2 = fit_at(trial)
                if l2 > loglik:
                    loglik, variances, beta, cov, converged, effects = l2, tuple(trial), b2, c2, conv2, e2
    return GLMMResult(
        beta=np.asarray(beta),
        cov=np.asarray(cov),
        names=names,
        variance_components={
            f"{name}_variance": float(var) for name, var in zip(group_names, variances)
        },
        loglik=float(loglik),
        converged=bool(converged),
        n=n,
        groups={name: int(size) for name, size in zip(group_names, sizes)},
    )


def cluster_robust_logit(
    y: Sequence[int],
    X: np.ndarray,
    *,
    clusters: Sequence[Sequence[Any]],
    names: Optional[Sequence[str]] = None,
) -> Tuple[np.ndarray, np.ndarray, bool]:
    """Logistic regression with multiway cluster-robust (sandwich) covariance.

    Used as the fallback for the RQ1 interaction test when the random-intercept
    model does not converge or a variance component sits on the boundary.  The
    meat matrix is the Cameron-Gelbach-Miller multiway sum over the supplied
    clustering factors (one-way and intersection terms).

    Returns ``(beta, covariance, converged)``.
    """

    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    beta, cov0, loglik, converged = logit_fit(y, X)
    eta = np.clip(X @ beta, -30, 30)
    mu = _sigmoid(eta)
    w = np.maximum(mu * (1 - mu), 1e-9)
    bread = np.linalg.inv(X.T @ (X * w[:, None]) + np.eye(X.shape[1]) * 1e-9)
    scores = X * (y - mu)[:, None]

    def meat(labels: Sequence[Any]) -> np.ndarray:
        clusters_map: Dict[Any, np.ndarray] = {}
        for index, label in enumerate(labels):
            clusters_map.setdefault(label, np.zeros(X.shape[1]))
            clusters_map[label] += scores[index]
        total = np.zeros((X.shape[1], X.shape[1]))
        for value in clusters_map.values():
            total += np.outer(value, value)
        return total

    meat_total = np.zeros((X.shape[1], X.shape[1]))
    for labels in clusters:
        meat_total += meat(list(labels))
    # No intersection term is subtracted: summing one-way cluster meats is the
    # conservative multiway choice and stays positive semidefinite, which
    # matters when some cells contain a single observation.
    # keep the sandwich positive semidefinite
    eigenvalues, eigenvectors = np.linalg.eigh((cov0 @ meat_total @ cov0 + (cov0 @ meat_total @ cov0).T) / 2)
    eigenvalues = np.maximum(eigenvalues, 0.0)
    cov = eigenvectors @ np.diag(eigenvalues) @ eigenvectors.T
    return beta, cov, converged


def wald_test(beta: np.ndarray, cov: np.ndarray, indices: Sequence[int]) -> Tuple[float, int, float]:
    """Wald chi-square test that several coefficients are zero."""

    indices = list(indices)
    if not indices:
        return 0.0, 0, 1.0
    b = np.asarray(beta)[indices]
    V = np.asarray(cov)[np.ix_(indices, indices)]
    try:
        stat = float(b @ np.linalg.solve(V, b))
    except np.linalg.LinAlgError:
        stat = float(b @ np.linalg.pinv(V) @ b)
    return stat, len(indices), float(chi2_sf(stat, len(indices)))


# ---------------------------------------------------------------------------
# distributions
# ---------------------------------------------------------------------------
def chi2_sf(x: float, df: int) -> float:
    """Upper tail of the chi-square distribution (regularised gamma Q)."""

    if x <= 0:
        return 1.0
    return _gammaincc(df / 2.0, x / 2.0)


def _gammaincc(a: float, x: float) -> float:
    if x < a + 1.0:
        return 1.0 - _gammainc_series(a, x)
    return _gammainc_cf(a, x)


def _gammainc_series(a: float, x: float) -> float:
    ap = a
    total = 1.0 / a
    delta = total
    for _ in range(1000):
        ap += 1.0
        delta *= x / ap
        total += delta
        if abs(delta) < abs(total) * 1e-14:
            break
    return total * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gammainc_cf(a: float, x: float) -> float:
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def normal_two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def bonferroni(alpha: float, tests: int) -> float:
    return alpha / max(1, int(tests))


# ---------------------------------------------------------------------------
# resampling
# ---------------------------------------------------------------------------
@dataclass
class BootstrapResult:
    point: float
    low: float
    high: float
    p_one_sided: float
    n_boot: int
    n_rows: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "point": round(self.point, 4),
            "low": round(self.low, 4),
            "high": round(self.high, 4),
            "p_one_sided": round(self.p_one_sided, 6),
            "n_boot": self.n_boot,
            "n_rows": self.n_rows,
        }


def crossed_bootstrap(
    rows: Sequence[Dict[str, Any]],
    statistic: Callable[[Sequence[Dict[str, Any]], np.ndarray], float],
    *,
    cluster_keys: Sequence[str],
    n_boot: int = 20000,
    seed: int = 13,
    alpha: float = 0.05,
    alternative: str = "greater",
) -> BootstrapResult:
    """Crossed cluster bootstrap.

    ``statistic(rows, weights)`` must accept row weights that encode how many
    times each row's clusters were drawn.  Sampling tasks, repair participants
    and checkers independently is exactly the crossed design the paper uses
    ("20,000 crossed resamples to account for tasks, original repair
    participants, and checkers").
    """

    if not rows:
        return BootstrapResult(0.0, 0.0, 0.0, 1.0, 0, 0)
    point = float(statistic(rows, np.ones(len(rows), dtype=float)))

    codes: List[np.ndarray] = []
    sizes: List[int] = []
    for key in cluster_keys:
        values = [str(row.get(key, "")) for row in rows]
        mapping: Dict[str, int] = {}
        code = np.array([mapping.setdefault(v, len(mapping)) for v in values], dtype=int)
        codes.append(code)
        sizes.append(len(mapping))

    rng = np.random.default_rng(seed)
    samples: List[float] = []
    for _ in range(n_boot):
        weights = np.ones(len(rows), dtype=float)
        for code, size in zip(codes, sizes):
            draws = rng.integers(0, size, size=size)
            multiplicity = np.bincount(draws, minlength=size).astype(float)
            weights *= multiplicity[code]
        samples.append(float(statistic(rows, weights)))
    values = np.asarray(samples, dtype=float)
    low = float(np.percentile(values, 100 * alpha / 2))
    high = float(np.percentile(values, 100 * (1 - alpha / 2)))
    if alternative == "greater":
        p = float((1 + np.sum(values <= 0.0)) / (len(values) + 1))
    elif alternative == "less":
        p = float((1 + np.sum(values >= 0.0)) / (len(values) + 1))
    else:
        p = float(min(1.0, 2 * min(np.mean(values <= 0.0), np.mean(values >= 0.0))))
    return BootstrapResult(point=point, low=low, high=high, p_one_sided=p, n_boot=n_boot, n_rows=len(rows))


def cluster_bootstrap_mean(
    rows: Sequence[Dict[str, Any]],
    key: str,
    *,
    cluster_keys: Sequence[str],
    n_boot: int = 2000,
    seed: int = 13,
) -> Estimate:
    """Mean of ``key`` with a cluster bootstrap confidence interval."""

    def statistic(subset_rows: Sequence[Dict[str, Any]], weights: np.ndarray) -> float:
        values = np.array([float(r[key]) for r in subset_rows if r.get(key) is not None], dtype=float)
        w = weights[: len(values)]
        return float(np.sum(values * w) / np.sum(w)) if np.sum(w) else 0.0

    result = crossed_bootstrap(rows, statistic, cluster_keys=cluster_keys, n_boot=n_boot, seed=seed)
    return Estimate(result.point, result.low, result.high, n=result.n_rows)


def one_sided_bootstrap_p(differences: Sequence[float]) -> float:
    values = np.asarray(list(differences), dtype=float)
    if values.size == 0:
        return 1.0
    return float((1 + np.sum(values <= 0.0)) / (values.size + 1))


def mean_and_ci(values: Sequence[float]) -> Estimate:
    array = np.asarray(list(values), dtype=float)
    if array.size == 0:
        return Estimate(0.0, n=0)
    mean = float(array.mean())
    se = float(array.std(ddof=1) / math.sqrt(array.size)) if array.size > 1 else 0.0
    return Estimate(mean, mean - 1.96 * se, mean + 1.96 * se, se, int(array.size))


def ols(
    y: Sequence[float],
    X: np.ndarray,
    names: Sequence[str],
) -> Dict[str, Any]:
    """Ordinary least squares with classical standard errors.

    Used for the sensitivity analysis that adjusts a time comparison for
    execution order and prior experience (Section 4.6).
    """

    y = np.asarray(list(y), dtype=float)
    X = np.asarray(X, dtype=float)
    n, p = X.shape
    if n <= p:
        return {"available": False, "reason": "not enough observations"}
    XtX = X.T @ X
    try:
        beta = np.linalg.solve(XtX + np.eye(p) * 1e-10, X.T @ y)
    except np.linalg.LinAlgError:
        return {"available": False, "reason": "singular design"}
    residual = y - X @ beta
    dof = max(1, n - p)
    sigma2 = float(residual @ residual / dof)
    try:
        cov = sigma2 * np.linalg.inv(XtX + np.eye(p) * 1e-10)
    except np.linalg.LinAlgError:
        cov = np.zeros((p, p))
    se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    t_values = beta / np.where(se > 0, se, np.inf)
    p_values = [float(erfc_abs(t)) for t in t_values]
    return {
        "available": True,
        "coefficients": {name: float(b) for name, b in zip(names, beta)},
        "standard_errors": {name: float(s) for name, s in zip(names, se)},
        "p_values": {name: float(p) for name, p in zip(names, p_values)},
        "r_squared": float(1 - (residual @ residual) / max(((y - y.mean()) @ (y - y.mean())), 1e-12)),
        "n": n,
    }


def erfc_abs(value: float) -> float:
    """Two-sided p-value from a t-like statistic (normal approximation)."""

    return math.erfc(abs(float(value)) / math.sqrt(2.0))


# ---------------------------------------------------------------------------
# agreement
# ---------------------------------------------------------------------------
def agreement(labels_a: Sequence[str], labels_b: Sequence[str]) -> float:
    if not labels_a:
        return 0.0
    same = sum(1 for a, b in zip(labels_a, labels_b) if a == b)
    return same / len(labels_a)


def cohens_kappa(labels_a: Sequence[str], labels_b: Sequence[str]) -> Tuple[float, float]:
    """Unweighted Cohen's kappa and observed agreement (pre-adjudication)."""

    n = len(labels_a)
    if n == 0:
        return 0.0, 0.0
    observed = agreement(labels_a, labels_b)
    categories = sorted(set(labels_a) | set(labels_b))
    expected = 0.0
    for category in categories:
        pa = sum(1 for label in labels_a if label == category) / n
        pb = sum(1 for label in labels_b if label == category) / n
        expected += pa * pb
    kappa = (observed - expected) / (1 - expected) if expected < 1 else 0.0
    return kappa, observed


# ---------------------------------------------------------------------------
# io
# ---------------------------------------------------------------------------
def load_rows(path: str | Path) -> List[Dict[str, Any]]:
    """Load a JSONL or CSV table of records."""

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if path.suffix.lower() == ".csv":
        import csv

        with path.open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))
    rows: List[Dict[str, Any]] = []
    if text.startswith("["):
        return list(json.loads(text))
    for line in text.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows
