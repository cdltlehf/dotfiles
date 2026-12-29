---
name: number-roles
description: Classify every number in an algorithm, model, or configuration as a determined value, input, free value, or numerical setting, and prefer determined values to free ones. Use when defining or reviewing a model, scoring rule, or configuration.
---

# Number roles

Name the role of every number before writing or reviewing a definition.
Roles are relative to the unit you are defining, such as a function,
module, or model, so the same value can take different roles in
different units. Take the first row that fits. If the unit leaves a
number's role open, state the role you assume and ask the author.

| Kind | Role |
| --- | --- |
| Determined value | Exact by math or by definition in a standard the unit adopts, such as the ratio of a circle's circumference to its diameter, or computed by the unit's definition from other numbers |
| Input | Data the unit receives or randomly draws each run |
| Free value | Number that changes the output beyond the stated tolerance |
| Numerical setting | Computation detail that leaves the output unchanged within the stated tolerance |

1.  **Prefer determined values to free values.**
2.  **Justify free values.** Write the source and reason beside each,
    such as "free value, tuned by cross-validation."
3.  **Check numerical settings.** Verify each against the stated
    tolerance, and treat an unchecked one as a free value.
4.  **Separate definition from method.** State the definition apart from
    the computation or estimation method, so methods can change without
    changing the definition.
5.  **Test changes.** Compare against evidence before replacing a free
    value with a determined value, and record the decision with
    `decision-records`.

## Examples

### Example 1

Unit: a physics calculation in the SI before 2019.

* Speed of light `c`: determined value, exact by definition.
* Elementary charge `e`: free value, CODATA recommended value.

### Example 2

Unit: the same calculation in the SI since 2019.

* Speed of light `c`: determined value, exact by definition.
* Elementary charge `e`: determined value, exact by definition.

### Example 3

Units: `standardize(x)` and a Gaussian density `pdf(x)`.

*   Mean in `standardize(x)`: determined value, `sum(x) / len(x)`.
*   Mean in `pdf(x)`: free value, fitted by maximum likelihood on
    training data that is not an input.
