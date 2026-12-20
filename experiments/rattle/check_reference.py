"""Independent test of the proposed rule. Does NOT run Rattle."""

def branches(evidence, binding, expected, reported):
    if reported < expected or expected < reported:
        return 0
    if binding < 1 or 1 < binding:
        return 0
    if evidence < 1 or 1 < evidence:
        return 0
    return 1

assert branches(1, 1, 35, 35) == 1
assert branches(1, 1, 35, 36) == 0
assert branches(0, 1, 35, 35) == 0
assert branches(1, 0, 35, 35) == 0
assert branches(2, 1, 35, 35) == 0
cases = accepted = 0
for evidence in (0, 1, 2, 255):
    for binding in (0, 1, 2, 255):
        for expected in range(256):
            for reported in range(256):
                actual = branches(evidence, binding, expected, reported)
                assert actual == int(evidence == binding == 1 and expected == reported)
                cases += 1
                accepted += actual
assert accepted == 256
print(f"Python reference only: {cases:,} cases; {accepted} accepts. Rattle not compiled or proved.")
