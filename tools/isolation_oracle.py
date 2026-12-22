#!/usr/bin/env python3
"""Count settled primitive output changes for two masked 8x8 UMUL circuits.

During sample t, a=t and b=gain. A block starts when t == phase mod 2L
and stays enabled for L samples. The cycle includes the transition from
255 back to 0. Only binary zero-delay gate outputs count. Inputs, gate
evaluations, hazards and physical energy are outside this model.

Each Python integer holds 256 parallel samples, one bit per 16-bit lane.
The spacing lets us sum up to 65535 gate levels without mixing samples.
"""
import argparse
import csv
import sys
from collections import deque

N = 256
STRIDE = 16
LENGTHS = tuple(1 << k for k in range(8))
MASK = (1 << (N * STRIDE)) - 1
ONES = sum(1 << (t * STRIDE) for t in range(N))
RAMP = [sum(((t >> bit) & 1) << (t * STRIDE) for t in range(N)) for bit in range(8)]


def multiplier(a, b):
    """Return every primitive output and the 16 product pins, LSB first."""
    gates = []

    def gate(bits):
        gates.append(bits)
        return bits

    product = [gate(a[0] & b[0])]
    carries = deque()
    for k in range(1, 16):
        terms, carries = carries, deque()
        if k % 2 == 0:
            terms.append(gate(a[k // 2] & b[k // 2]))

        def reduce_pair(x, y):
            # Consume an incoming carry, diagonal or earlier parity if
            # available. Each carry and parity gate counts separately.
            z = terms.popleft() if terms else None
            carry = gate(x & y)
            parity = gate(x ^ y)
            if z is not None:
                propagate = gate(x | y)
                passed = gate(propagate & z)
                carry = gate(carry | passed)
                parity = gate(parity ^ z)
            carries.append(carry)
            terms.append(parity)

        # Reflected partial products enter the same adder, from the
        # outermost pair inwards. Reduce the rest in FIFO order.
        for i in range(max(0, k - 7), (k + 1) // 2):
            j = k - i
            reduce_pair(gate(a[i] & b[j]), gate(a[j] & b[i]))
        while len(terms) >= 2:
            reduce_pair(terms.popleft(), terms.popleft())
        if len(terms) != 1:
            raise AssertionError("missing column result")
        # The last carry is wired through a visible buffer.
        product.append(gate(terms[0]) if k == 15 else terms[0])

    if len(gates) != 369 or carries:
        raise AssertionError("unexpected UMUL structure")
    return gates, product


def unpack(word):
    return [(word >> (t * STRIDE)) & 65535 for t in range(N)]


def activity(nodes):
    """High pins at t and transitions from t-1 to t, including wrap."""
    def prior(word):
        return ((word << STRIDE) & MASK) | (word >> ((N - 1) * STRIDE))

    return unpack(sum(nodes)), unpack(sum(word ^ prior(word) for word in nodes))


def gated(weights, edges, length):
    """Count the cost of zeroing these pins outside each high block."""
    totals = [0] * (2 * length)
    prefix = [0]
    for edge in edges * 2:
        prefix.append(prefix[-1] + edge)
    # Every possible block start occurs once across all phases. Enter
    # from zero, add interior edges, then return to zero. At L=1 there
    # is no interior edge and the one sample's weight is charged twice.
    for start in range(N):
        end = start + length - 1
        interior = prefix[end + 1] - prefix[start + 1]
        totals[start % len(totals)] += weights[start] + interior + weights[end % N]
    # Over all phases, every edge lies inside L-1 blocks. Each sample
    # also appears once at entry and once at exit from a block.
    if sum(totals) != (length - 1) * sum(edges) + 2 * sum(weights):
        raise AssertionError("phase sum disagrees with block boundary count")
    return totals


def rows(gain):
    """Yield totals and separate multiplier/MUX counts for every phase."""
    if not 0 <= gain < N:
        raise ValueError("gain must be an unsigned byte")
    b = [ONES if gain & (1 << bit) else 0 for bit in range(8)]
    gates, product = multiplier(RAMP, b)
    if unpack(sum(pin << i for i, pin in enumerate(product))) != [t * gain for t in range(N)]:
        raise AssertionError("product disagrees with ordinary integer arithmetic")

    body = activity(gates)
    inputs = activity(RAMP + b)
    outputs = activity(product)
    plain_mul = sum(body[1])
    # The plain multiplier always runs. Its output MUX pins are masked.
    # The isolated input MUX pins and all UMUL nodes are zero when off.
    for length in LENGTHS:
        plain_mux = gated(*outputs, length)
        isolated_mux = gated(*inputs, length)
        isolated_mul = gated(*body, length)
        for phase in range(2 * length):
            yield dict(gain=gain, length=length, phase=phase,
                       plain=plain_mul + plain_mux[phase],
                       isolated=isolated_mul[phase] + isolated_mux[phase],
                       plain_mul=plain_mul, plain_mux=plain_mux[phase],
                       isolated_mul=isolated_mul[phase], isolated_mux=isolated_mux[phase])


def counts(gain):
    """Map (length, phase) to (plain, isolated) total gate toggles."""
    return {(r["length"], r["phase"]): (r["plain"], r["isolated"]) for r in rows(gain)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gain", type=int, nargs="+", choices=range(N), metavar="GAIN")
    args = parser.parse_args()
    output = None
    for gain in args.gain:
        for row in rows(gain):
            if output is None:
                output = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                output.writeheader()
            output.writerow(row)
