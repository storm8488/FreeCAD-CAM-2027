# SPDX-License-Identifier: LGPL-2.1-or-later
"""Cusp spacing for radial passes on a convex cylinder (all lengths in mm).

At the midpoint of two radial passes, q = R + h and half their angular
spacing is a. The cutter sees d = q*sin(a), z = q*cos(a)-R. Solve z = rise(d)
using the same cutter specification as OpenCamLib. The finite cutting
footprint is also a bound. Axial spacing (helix pitch) uses the plane limit.
"""

import math

from ..i18n import UserError


def _profile(spec):
    """Return (flat radius, corner radius, taper half-angle, outer radius)."""
    kind = spec[0]
    if kind == "cyl":
        return spec[1] / 2., 0., 0., spec[1] / 2.
    if kind == "drop":
        return spec[1] / 2. - spec[2], spec[2], 0., spec[1] / 2.
    if kind == "cone":
        return 0., 0., spec[2], spec[1] / 2.
    if kind == "cylcone":
        return spec[1] / 2., 0., spec[3], spec[2] / 2.
    if kind == "ballcone":
        return 0., spec[1] / 2., spec[3], spec[2] / 2.
    if kind == "bullcone":
        return spec[1] / 2. - spec[2], spec[2], spec[4], spec[3] / 2.
    raise UserError("rotary scallop: unsupported cutter profile")


def profile_rise(spec, distance):
    """Exact lower cutting profile, including the tangent corner/cone join."""
    flat, corner, angle, outer = _profile(spec)
    d = abs(distance)
    if d > outer + 1e-12:
        return float("inf")
    if d <= flat:
        return 0.
    join = flat + corner * math.cos(angle)
    if corner and d <= join:
        x = d - flat
        # Stable near zero, unlike corner - sqrt(...).
        return x * x / (corner + math.sqrt(max(0., corner * corner - x * x)))
    if angle:
        return corner * (1. - math.sin(angle)) + (d - join) / math.tan(angle)
    return corner


def stepover(spec, height, radius=None):
    """Maximum arc spacing at ``radius``; None means axial/planar spacing.

The angular pitch computed at the largest part radius bounds every smaller
local cylinder: q*cos(a)-R increases as R decreases, while rise(q*sin(a))
decreases. This permits the existing uniform-angle grid without relaxing
the target in hollows. It is not a bound for arbitrary slopes/concavities.
"""
    if not math.isfinite(height) or height <= 0.:
        raise UserError("rotary scallop: the height must be finite and positive")
    if radius is not None and (not math.isfinite(radius) or radius <= 0.):
        raise UserError("rotary scallop: the radius must be finite and positive")
    outer = _profile(spec)[3]
    lo, hi = 0., outer
    if radius is not None:
        q = radius + height
        # At this distance even a flat cutter reaches the target cusp.
        hi = min(hi, math.sqrt(height * (2 * radius + height)))
    for _ in range(60):
        d = (lo + hi) / 2.
        if radius is None:
            available = height
        else:
            # q*cos(a)-R, avoiding subtraction of nearly equal radii.
            available = height - d * d / (q + math.sqrt(max(0., q * q - d * d)))
        if profile_rise(spec, d) <= available:
            lo = d
        else:
            hi = d
    return 2. * lo if radius is None else 2. * radius * math.asin(lo / q)


def resolve_stepover(spec, params, radius):
    """Records without a mode are legacy/manual; never reinterpret their step."""
    mode = params.get("stepover_mode", "manual")
    if mode == "manual":
        return params["stepover"]
    if mode != "scallop":
        raise UserError("rotary scallop: unknown stepover mode")
    return stepover(spec, params.get("scallop_height", 0.01), None if params.get("spiral") else radius)
