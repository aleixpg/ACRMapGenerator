"""The builder's level (docs/acrmgpack.md, "Older and newer versions"): a whole number raised with each change of the
Stage IR that matters to the builder (builder/). Build writes it into stage.json, and a stage pack carries it, so that an
app knows whether its builder can build a stage made with another version."""

LEVEL = 1  # what this app writes, and the highest its builder knows
NEEDS = 1  # the lowest level whose builder still builds properly what this app writes
OLDEST = 1  # the oldest Stage IR this builder still reads


def written() -> dict:
    """stage.json's `builder`."""
    return {"made_for": LEVEL, "needs": NEEDS}


def of(ir: dict) -> dict | None:
    """The `builder` of a stage.json; None for a Stage IR from before the level was written, or a wrong one."""
    b = ir.get("builder")
    if not isinstance(b, dict):
        return None
    made_for, needs = b.get("made_for"), b.get("needs")
    if type(made_for) is not int or type(needs) is not int or not 1 <= needs <= made_for:
        return None
    return {"made_for": made_for, "needs": needs}
