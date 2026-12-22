"""Independent stuck-at detection masks for examples/ripple8.ew.

Bit k of each Python integer represents left = k >> 8, right = k & 255.
Signal lists are least significant lane first, so CAT high low is low + high.
"""

CASES = 1 << 16
ALL = (1 << CASES) - 1


def _input(bit):
    # From case zero upward this lane alternates blocks of zeros and ones.
    block = 1 << bit
    return int(("1" * block + "0" * block) * (CASES // (2 * block)), 2)


def _adder(inputs, fault=None, forced=0):
    sites = []

    def stem(name, value):
        sites.append(name)
        return forced if name == fault else value

    def bus(name, values):
        lanes = list(values)
        for i in reversed(range(len(lanes))):
            lanes[i] = stem(f"{name}[{i}]", lanes[i])
        return lanes

    left = bus("left", inputs[8:])
    right = bus("right", inputs[:8])
    carry = 0  # The low cell's tied-low input is not a fault site.
    halves = []
    for offset, group, word, cout in ((0, "low", "lo", "mid"), (4, "high", "hi", "carry")):
        prefix = f"dut__{group}__"
        sums = []
        for i in range(4):
            a, b = left[offset + i], right[offset + i]
            cell = f"{prefix}bit{i}__"
            partial = stem(cell + "partial", a ^ b)
            sums.append(stem(f"{prefix}s{i}", partial ^ carry))
            generated = stem(cell + "generated", a & b)
            either = stem(cell + "either", a | b)
            passed = stem(cell + "passed", either & carry)
            name = f"{prefix}c{i + 1}" if i < 3 else "dut__" + cout
            carry = stem(name, generated | passed)

        lo = bus(prefix + "lo", sums[:2])
        hi = bus(prefix + "hi", sums[2:])
        halves.append(bus("dut__" + word, lo + hi))

    top = bus("dut__top", halves[1] + [carry])
    return bus("result", halves[0] + top), sites


def bit_masks():
    """Map each fault to the cases where result bit k changes."""
    inputs = [_input(i) for i in range(16)]
    good, sites = _adder(inputs)
    result = {}
    for site in sites:
        for stuck in (0, 1):
            faulty, _ = _adder(inputs, site, ALL if stuck else 0)
            result[site, stuck] = tuple(a ^ b for a, b in zip(good, faulty))
    return result


def masks():
    """Map (stem, stuck bit) to nine masks. Index k observes result[8:k]."""
    result = {}
    for fault, bits in bit_masks().items():
        combined = list(bits)
        for k in reversed(range(8)):
            combined[k] |= combined[k + 1]
        result[fault] = tuple(combined)
    return result
