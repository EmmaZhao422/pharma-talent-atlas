"""Survival analysis of posting durations with left truncation and right censoring.

Each posting contributes a triple ``(entry, exit, event)`` in days since its time origin
(the ATS-reported posting date):

* ``entry``: age at which we first observed it (0 if we saw it open; > 0 if it was already
  open when crawling started - *left truncation* / delayed entry);
* ``exit``: age at closure (``event=True``) or at last observation (``event=False``,
  *right censoring*).

A posting is in the risk set at time ``t`` iff ``entry < t <= exit``. Ignoring left
truncation (treating old postings as if observed from day 0) overstates survival, because
postings that closed before our first crawl are never seen (length-biased sampling).

References: Kaplan & Meier (1958); Turnbull (1976) and Tsai, Jewell & Wang (1987) for
truncation; Greenwood (1926) variance; Mantel (1966) log-rank; Cox (1972).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass
class KMResult:
    times: np.ndarray  # distinct event times
    n_at_risk: np.ndarray
    n_events: np.ndarray
    survival: np.ndarray  # S(t) just after each event time
    std_err: np.ndarray  # Greenwood standard error of S(t)
    ci_low: np.ndarray  # log-log transformed 95% confidence band
    ci_high: np.ndarray
    n_subjects: int
    n_events_total: int

    def survival_at(self, t: float) -> float:
        """S(t): step function, 1.0 before the first event time."""
        idx = np.searchsorted(self.times, t, side="right") - 1
        return 1.0 if idx < 0 else float(self.survival[idx])

    def median(self) -> float | None:
        """Smallest t with S(t) <= 0.5, or ``None`` if the curve never gets there."""
        below = np.nonzero(self.survival <= 0.5)[0]
        return float(self.times[below[0]]) if len(below) else None

    def quantile(self, q: float) -> float | None:
        below = np.nonzero(self.survival <= 1.0 - q)[0]
        return float(self.times[below[0]]) if len(below) else None


def _clean(
    entry: np.ndarray | list[float], exit_: np.ndarray | list[float], event: np.ndarray | list[bool]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    e = np.asarray(entry, dtype=float)
    x = np.asarray(exit_, dtype=float)
    d = np.asarray(event, dtype=bool)
    if not (len(e) == len(x) == len(d)):
        raise ValueError("entry, exit and event must have the same length")
    keep = ~np.isnan(e) & ~np.isnan(x) & (x > e)  # zero-length exposure carries no information
    return e[keep], x[keep], d[keep]


def kaplan_meier(
    exit_: np.ndarray | list[float],
    event: np.ndarray | list[bool],
    entry: np.ndarray | list[float] | None = None,
    alpha: float = 0.05,
) -> KMResult:
    """Product-limit estimator with optional delayed entry.

    ``S(t) = prod_{t_j <= t} (1 - d_j / n_j)`` where ``n_j = #{i: entry_i < t_j <= exit_i}``.
    Note: with left truncation the estimate is conditional on surviving past the smallest
    entry time, and early risk sets can be tiny (wide confidence bands).
    """
    if entry is None:
        entry = np.zeros(len(exit_))
    e, x, d = _clean(entry, exit_, event)
    times = np.unique(x[d])
    n_at_risk = np.array([int(np.sum((e < t) & (x >= t))) for t in times], dtype=int)
    n_events = np.array([int(np.sum((x == t) & d)) for t in times], dtype=int)
    with np.errstate(divide="ignore", invalid="ignore"):
        hazard = np.where(n_at_risk > 0, n_events / n_at_risk, 0.0)
        surv = np.cumprod(1.0 - hazard)
        gw_terms = np.where(
            n_at_risk > n_events, n_events / (n_at_risk * (n_at_risk - n_events)), 0.0
        )
        gw = np.cumsum(gw_terms)
        se = surv * np.sqrt(gw)
        z = stats.norm.ppf(1 - alpha / 2)
        # log(-log) interval; undefined where S is 0 or 1
        valid = (surv > 0) & (surv < 1)
        theta = np.where(valid, z * np.sqrt(gw) / np.abs(np.log(np.where(valid, surv, 0.5))), 0.0)
        lo = np.where(valid, surv ** np.exp(theta), surv)
        hi = np.where(valid, surv ** np.exp(-theta), surv)
    return KMResult(times, n_at_risk, n_events, surv, se, lo, hi, len(x), int(d.sum()))


@dataclass
class LogRankResult:
    statistic: float
    dof: int
    p_value: float
    observed: dict[str, float]
    expected: dict[str, float]


def logrank_test(
    exit_: np.ndarray | list[float],
    event: np.ndarray | list[bool],
    groups: np.ndarray | list[str],
    entry: np.ndarray | list[float] | None = None,
) -> LogRankResult:
    """K-sample log-rank test (Mantel-Haenszel), valid under delayed entry because risk
    sets are recomputed at every event time."""
    g_all = np.asarray(groups, dtype=object)
    if entry is None:
        entry = np.zeros(len(g_all))
    e0 = np.asarray(entry, dtype=float)
    x0 = np.asarray(exit_, dtype=float)
    d0 = np.asarray(event, dtype=bool)
    keep = ~np.isnan(e0) & ~np.isnan(x0) & (x0 > e0)
    e, x, d, g = e0[keep], x0[keep], d0[keep], g_all[keep]
    labels = sorted({str(v) for v in g})
    k = len(labels)
    if k < 2:
        raise ValueError("log-rank test needs at least two groups")
    gi = np.array([labels.index(str(v)) for v in g])
    obs = np.zeros(k)
    exp = np.zeros(k)
    cov = np.zeros((k, k))
    for t in np.unique(x[d]):
        at_risk = (e < t) & (x >= t)
        n = at_risk.sum()
        died = (x == t) & d
        dj = died.sum()
        if n == 0:
            continue
        n_g = np.array([np.sum(at_risk & (gi == j)) for j in range(k)], dtype=float)
        d_g = np.array([np.sum(died & (gi == j)) for j in range(k)], dtype=float)
        obs += d_g
        exp += dj * n_g / n
        if n > 1:
            factor = dj * (n - dj) / (n * n * (n - 1))
            cov += factor * (n * np.diag(n_g) - np.outer(n_g, n_g))
    diff = (obs - exp)[:-1]
    v = cov[:-1, :-1]
    stat = float(diff @ np.linalg.pinv(v) @ diff) if np.any(v) else 0.0
    p = float(stats.chi2.sf(stat, k - 1))
    return LogRankResult(
        stat, k - 1, p, dict(zip(labels, obs.tolist(), strict=True)),
        dict(zip(labels, exp.tolist(), strict=True)),
    )


@dataclass
class CoxResult:
    coef: np.ndarray
    std_err: np.ndarray
    z: np.ndarray
    p_value: np.ndarray
    hazard_ratio: np.ndarray
    log_likelihood: float
    n_iter: int
    converged: bool


def cox_ph(
    covariates: np.ndarray,
    exit_: np.ndarray | list[float],
    event: np.ndarray | list[bool],
    entry: np.ndarray | list[float] | None = None,
    max_iter: int = 50,
    tol: float = 1e-8,
) -> CoxResult:
    """Cox proportional-hazards model by Newton-Raphson on the Breslow partial likelihood,
    with delayed entry (risk set at t: ``entry < t <= exit``). Small and dependency-free;
    for serious modelling use ``lifelines`` and check the PH assumption."""
    xmat = np.asarray(covariates, dtype=float)
    if xmat.ndim == 1:
        xmat = xmat[:, None]
    if entry is None:
        entry = np.zeros(len(xmat))
    e0 = np.asarray(entry, dtype=float)
    x0 = np.asarray(exit_, dtype=float)
    d0 = np.asarray(event, dtype=bool)
    keep = (x0 > e0) & ~np.isnan(xmat).any(axis=1)
    e, x, d, z = e0[keep], x0[keep], d0[keep], xmat[keep]
    p = z.shape[1]
    beta = np.zeros(p)
    event_times = np.unique(x[d])
    risk_sets = [(e < t) & (x >= t) for t in event_times]
    death_sets = [(x == t) & d for t in event_times]
    loglik = -np.inf
    converged = False
    it = 0
    for it in range(1, max_iter + 1):  # noqa: B007
        eta = z @ beta
        w = np.exp(eta - eta.max())
        grad = np.zeros(p)
        hess = np.zeros((p, p))
        ll = 0.0
        for rs, ds in zip(risk_sets, death_sets, strict=True):
            dj = ds.sum()
            s0 = w[rs].sum()
            s1 = (w[rs, None] * z[rs]).sum(axis=0)
            s2 = (w[rs, None, None] * z[rs, :, None] * z[rs, None, :]).sum(axis=0)
            mean = s1 / s0
            ll += (eta[ds] - eta.max()).sum() - dj * np.log(s0)
            grad += z[ds].sum(axis=0) - dj * mean
            hess -= dj * (s2 / s0 - np.outer(mean, mean))
        step = np.linalg.solve(hess - 1e-10 * np.eye(p), grad)
        beta = beta - step
        if abs(ll - loglik) < tol:
            converged = True
            loglik = ll
            break
        loglik = ll
    info = -hess
    cov = np.linalg.pinv(info)
    se = np.sqrt(np.clip(np.diag(cov), 0, None))
    with np.errstate(divide="ignore", invalid="ignore"):
        zstat = np.where(se > 0, beta / se, np.nan)
    pval = 2 * stats.norm.sf(np.abs(zstat))
    return CoxResult(beta, se, zstat, pval, np.exp(beta), float(loglik), it, converged)
