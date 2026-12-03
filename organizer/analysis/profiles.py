"""Recommendation-range profiles mapping min_confidence (0.0..1.0) to scoring & gate parameters."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    cutoff: float
    affinity_floor: float
    effective_min_conf: float
    gap: float
    competitive_gap: float
    context_mult: float
    rare_lex: float
    series_gap: int
    burst_gap: int
    session_floor: float
    session_url_floor: float
    companion_pad: int


# Anchor presets for broad (0.5), balanced (0.7), strict (0.9), and boundary endpoints.
ANCHORS: tuple[tuple[float, Profile], ...] = (
    (0.0, Profile(0.38, 0.36, 0.00, 0.02, 0.08, 1.40, 0.15, 86400, 600, 0.74, 0.80, 600)),
    (0.5, Profile(0.44, 0.42, 0.50, 0.04, 0.10, 1.30, 0.20, 86400, 420, 0.72, 0.78, 420)),
    (0.7, Profile(0.54, 0.52, 0.70, 0.07, 0.18, 1.00, 0.30, 14400, 180, 0.68, 0.76, 180)),
    (0.9, Profile(0.62, 0.62, 0.90, 0.12, 0.24, 0.80, 0.45, 3600, 90, 0.00, 0.00, 60)),
    (1.0, Profile(0.70, 0.70, 1.00, 0.16, 0.28, 0.70, 0.55, 1800, 60, 0.00, 0.00, 0)),
)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def profile_for(min_confidence: float) -> Profile:
    """Return a smoothly interpolated Profile for any min_confidence in [0.0, 1.0]."""
    m = max(0.0, min(1.0, float(min_confidence)))
    for idx in range(len(ANCHORS) - 1):
        x0, p0 = ANCHORS[idx]
        x1, p1 = ANCHORS[idx + 1]
        if m <= x1:
            if abs(m - x0) < 1e-9:
                return p0
            if abs(m - x1) < 1e-9:
                return p1
            t = (m - x0) / (x1 - x0)
            # Focus session standalone floor turns off cleanly above 0.80.
            sess_floor = 0.0 if m >= 0.85 else _lerp(p0.session_floor, p1.session_floor, t)
            sess_url = 0.0 if m >= 0.85 else _lerp(p0.session_url_floor, p1.session_url_floor, t)
            return Profile(
                cutoff=round(_lerp(p0.cutoff, p1.cutoff, t), 4),
                affinity_floor=round(_lerp(p0.affinity_floor, p1.affinity_floor, t), 4),
                effective_min_conf=round(_lerp(p0.effective_min_conf, p1.effective_min_conf, t), 4),
                gap=round(_lerp(p0.gap, p1.gap, t), 4),
                competitive_gap=round(_lerp(p0.competitive_gap, p1.competitive_gap, t), 4),
                context_mult=round(_lerp(p0.context_mult, p1.context_mult, t), 4),
                rare_lex=round(_lerp(p0.rare_lex, p1.rare_lex, t), 4),
                series_gap=round(_lerp(p0.series_gap, p1.series_gap, t)),
                burst_gap=round(_lerp(p0.burst_gap, p1.burst_gap, t)),
                session_floor=round(sess_floor, 4),
                session_url_floor=round(sess_url, 4),
                companion_pad=round(_lerp(p0.companion_pad, p1.companion_pad, t)),
            )
    return ANCHORS[-1][1]
