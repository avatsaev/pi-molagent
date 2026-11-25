"""dihedral_geom.py — dihedral angle computation + Rodrigues rotation.

Pure-stdlib (math only). No numpy required.
"""
import math


def vsub(a, b): return [a[i] - b[i] for i in range(3)]
def vadd(a, b): return [a[i] + b[i] for i in range(3)]
def vscale(a, s): return [a[i] * s for i in range(3)]
def vdot(a, b): return sum(a[i] * b[i] for i in range(3))
def vcross(a, b):
    return [a[1]*b[2] - a[2]*b[1],
            a[2]*b[0] - a[0]*b[2],
            a[0]*b[1] - a[1]*b[0]]
def vnorm(a):
    n = math.sqrt(vdot(a, a))
    if n == 0:
        raise ValueError("zero-length vector")
    return [a[i] / n for i in range(3)]


def compute_dihedral(p1, p2, p3, p4):
    """Signed dihedral in degrees, IUPAC sign convention (same as LAMMPS and
    Gaussian): looking down p2->p3, positive = clockwise rotation of p4 relative
    to p1. Test: (1,0,0),(0,0,0),(0,0,1),(0,1,1) -> +90."""
    b1 = vsub(p2, p1); b2 = vsub(p3, p2); b3 = vsub(p4, p3)
    n1 = vcross(b1, b2); n2 = vcross(b2, b3)
    b2_hat = vnorm(b2)
    m1 = vcross(n1, b2_hat)
    return -math.degrees(math.atan2(vdot(m1, n2), vdot(n1, n2)))


def rotate_around_axis(p, axis_p1, axis_p2, theta_deg):
    """Right-hand Rodrigues rotation of point p around (axis_p1 → axis_p2) by theta deg.

    NOTE: positive right-hand rotation around (p2→p3) DECREASES the standard atan2-based
    dihedral by the same amount. So when calling this to set a dihedral to a target,
    pass theta = -(target_phi - current_phi) (see rotate_dihedral_to below).
    """
    th = math.radians(theta_deg)
    k = vnorm(vsub(axis_p2, axis_p1))
    p_rel = vsub(p, axis_p1)
    cos_t, sin_t = math.cos(th), math.sin(th)
    term1 = vscale(p_rel, cos_t)
    term2 = vscale(vcross(k, p_rel), sin_t)
    term3 = vscale(k, vdot(k, p_rel) * (1.0 - cos_t))
    rotated = vadd(vadd(term1, term2), term3)
    return vadd(rotated, axis_p1)


def fold360(angle_deg):
    """Fold angle into [0, 360)."""
    return angle_deg % 360.0


def angular_distance(a, b):
    """Smallest signed difference (a - b) folded into (-180, 180]."""
    d = (a - b) % 360.0
    if d > 180.0:
        d -= 360.0
    return d
