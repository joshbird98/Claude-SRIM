"""Counter-based random numbers for reproducible, thread-count-independent runs.

Every ion history gets its own xoshiro256** stream, seeded with SplitMix64 from
(run seed, ion index). A run therefore gives identical results whether it uses
1 or 32 threads, and more ions can be added to a finished run later.
"""

import numpy as np
from numba import njit, uint64

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_M1 = np.uint64(0xBF58476D1CE4E5B9)
_M2 = np.uint64(0x94D049BB133111EB)
_S30 = np.uint64(30)
_S27 = np.uint64(27)
_S31 = np.uint64(31)
_S17 = np.uint64(17)
_S45 = np.uint64(45)
_S11 = np.uint64(11)
_S7 = np.uint64(7)
_S57 = np.uint64(57)
_FIVE = np.uint64(5)
_NINE = np.uint64(9)
_INV53 = 1.0 / 9007199254740992.0  # 2**-53


@njit(cache=True, inline="always")
def _rotl(x, k, kc):
    return (x << k) | (x >> kc)


@njit(cache=True)
def _splitmix(x):
    x = x + _GOLDEN
    z = x
    z = (z ^ (z >> _S30)) * _M1
    z = (z ^ (z >> _S27)) * _M2
    z = z ^ (z >> _S31)
    return x, z


@njit(cache=True)
def seed_state(state, seed, index):
    """Initialise a 4-word xoshiro256** state for one ion history."""
    x = uint64(seed) ^ (uint64(index) * _GOLDEN + uint64(0x632BE59BD9B4E019))
    for i in range(4):
        x, z = _splitmix(x)
        state[i] = z
    if state[0] == 0 and state[1] == 0 and state[2] == 0 and state[3] == 0:
        state[0] = uint64(1)


@njit(cache=True, inline="always")
def next_u64(state):
    s0 = state[0]
    s1 = state[1]
    s2 = state[2]
    s3 = state[3]
    result = _rotl(s1 * _FIVE, _S7, _S57) * _NINE
    t = s1 << _S17
    s2 ^= s0
    s3 ^= s1
    s1 ^= s2
    s0 ^= s3
    s2 ^= t
    s3 = _rotl(s3, _S45, np.uint64(19))
    state[0] = s0
    state[1] = s1
    state[2] = s2
    state[3] = s3
    return result


@njit(cache=True, inline="always")
def uniform(state):
    """Uniform double in (0, 1)."""
    return ((next_u64(state) >> _S11) + 0.5) * _INV53


@njit(cache=True)
def gauss(state):
    """Standard normal deviate (Box-Muller)."""
    u1 = uniform(state)
    u2 = uniform(state)
    return np.sqrt(-2.0 * np.log(u1)) * np.cos(2.0 * np.pi * u2)


@njit(cache=True)
def gamma_unit(state, k):
    """Gamma(k, 1) deviate (Marsaglia & Tsang), valid for any shape k > 0."""
    boost = 1.0
    if k < 1.0:
        boost = uniform(state) ** (1.0 / k)
        k = k + 1.0
    d = k - 1.0 / 3.0
    c = 1.0 / np.sqrt(9.0 * d)
    while True:
        x = gauss(state)
        v = 1.0 + c * x
        if v <= 0.0:
            continue
        v = v * v * v
        u = uniform(state)
        if u < 1.0 - 0.0331 * x * x * x * x:
            return d * v * boost
        if np.log(u) < 0.5 * x * x + d * (1.0 - v + np.log(v)):
            return d * v * boost


@njit(cache=True)
def energy_loss_sample(state, mean, sigma):
    """Random electronic energy loss with the given mean and standard deviation.

    Uses a Gaussian when the spread is small and a Gamma distribution otherwise, so the
    loss is never negative and its average is exactly `mean` (a clipped Gaussian would
    bias the loss upwards for slow heavy ions on short steps).
    """
    if sigma <= 0.0 or mean <= 0.0:
        return mean
    if sigma < 0.25 * mean:
        v = mean + sigma * gauss(state)
        return v if v > 0.0 else 0.0
    k = (mean / sigma) ** 2
    theta = sigma * sigma / mean
    return gamma_unit(state, k) * theta


@njit(cache=True)
def energy_loss_sample_clipped(state, mean, sigma):
    """Gaussian energy loss clipped symmetrically to [0, 2 mean] (mean-preserving).

    When the spread is large compared with the mean (slow ions, short steps) the
    clipping caps the variance, so straggling fades out at low energy as in SRIM.
    """
    if sigma <= 0.0 or mean <= 0.0:
        return mean
    v = mean + sigma * gauss(state)
    if v < 0.0:
        return 0.0
    if v > 2.0 * mean:
        return 2.0 * mean
    return v
