"""Count full-coverage sets of four distinct binary additions."""
from itertools import combinations, product
from math import comb


def count_by_width():
    """Enumerate the possible next columns of four labeled additions."""
    columns = list(product(range(4), repeat=4))  # 0=00, 1=01, 2=10, 3=11
    low = sum(col.count(3) == 2 and any(s in (1, 2) for s in col)
              and any(not (s & 1) for s in col) and any(not (s & 2) for s in col)
              for col in columns)
    transitions = {}
    for m in (2, 3):
        # The first m rows carry in. Permuting rows gives identical counts.
        totals = {2: 0, 3: 0}
        for col in columns:
            if 0 not in col[:m] or not any(s in (1, 2) for s in col[:m]) or 3 not in col[m:]:
                continue
            carry_out = sum(s == 3 or (i < m and s != 0) for i, s in enumerate(col))
            totals[carry_out] += 1
        transitions[m] = totals
    if low != 36 or transitions != {2: {2: 24, 3: 4}, 3: {2: 6, 3: 24}}:
        raise ValueError("unexpected column counts")
    ordered = {2: low, 3: 0}
    by_width = {}
    for width in range(2, 9):
        ordered = {n: sum(ordered[m] * transitions[m][n] for m in ordered) for n in ordered}
        total, remainder = divmod(sum(ordered.values()), 24)
        if remainder:
            raise ValueError("row permutations did not divide evenly")
        by_width[width] = total
    return by_width


def direct_count(width, reference):
    """Enumerate all four-element test sets on a two- or three-bit adder.

    Keep the low cells of the reference and set all higher input bits
    to zero. An error in the last carry appears unmasked at the next
    sum bit. Additional bus copies duplicate the sum or carry conditions.
    """
    if width not in (2, 3):
        raise ValueError("direct enumeration is limited to widths 2 and 3")
    sites = []
    for i in range(width):
        sites += [f"left[{i}]", f"right[{i}]", f"dut__low__s{i}", f"dut__low__c{i+1}"]
        sites += [f"dut__low__bit{i}__{n}" for n in ("partial", "generated", "either", "passed")]
    coverage = []
    for left, right in product(range(1 << width), repeat=2):
        index = 256 * left + right
        faults = (reference[name, stuck][0] for name in sites for stuck in (0, 1))
        coverage.append(sum(((mask >> index) & 1) << j for j, mask in enumerate(faults)))
    required = 0
    for row in coverage:
        required |= row
    return sum(a | b | c | d == required for a, b, c, d in combinations(coverage, 4))


def verify(reference):
    by_width = count_by_width()
    for width in (2, 3):
        if direct_count(width, reference) != by_width[width]:
            raise ValueError(f"four-test count mismatch at width {width}")
    if by_width[8] != 23_061_335_040:
        raise ValueError("unexpected eight-bit count")
    return by_width[8], comb(65536, 4)


if __name__ == "__main__":
    from ripple_fault_oracle import masks
    success, total = verify(masks())
    print(f"{success:,} of {total:,} four-addition sets cover all detectable faults.")
    print(f"One in {total / success:,.0f} for four distinct uniform input pairs.")
