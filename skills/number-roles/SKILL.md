---
name: number-roles
description: Classify every number in an algorithm, model, or configuration as an input, defined constant, derived value, parameter, hyperparameter, chosen constant, or numerical setting, and prefer formulas that add no fitted or chosen numbers. Use when defining or reviewing a model, scoring rule, or configuration.
---

# Number roles

Name the role of every number before writing or reviewing a definition.
Classify each number relative to the unit you are defining, such as a
function, module, or model; the same value can take different roles in
different units. A sample mean is derived inside `standardize(x)` but a
parameter of a fitted Gaussian. If the unit's purpose leaves a role
open, state the role you assume and ask its author. Rows run from
necessary to arbitrary, and each number takes the first row whose test
it passes.

| Kind | Role | Test |
| --- | --- | --- |
| Input | Run-time data | Is it data the unit operates on, supplied by its caller on each use? |
| Defined constant | Fixed standard such as `c`, `pi`, or the published cosmological constant | Do math, physics, or a published standard such as SI fix it? |
| Derived value | Formula output | Does a formula over other numbers compute it, rather than the unit solving an objective for it or anyone choosing it? |
| Parameter | Learned model value | Does optimizing an objective on data determine it, iteratively or in closed form, and does the unit's output formula use it directly rather than through another fit? |
| Hyperparameter | Fit control | Does it configure the fit or its optimizer, changing what the fit learns beyond a stated tolerance? |
| Chosen constant | Policy or threshold such as `0.7` | Does anyone fix it manually outside the fit, changing the defined output beyond a stated tolerance? |
| Numerical setting | Computation detail such as a tolerance or cap | Does changing it leave the defined output unchanged within a stated tolerance? |

1.  **Derive before fitting.** Prefer formulas that add no fitted or
    chosen numbers when theory or evidence supports them.
2.  **Justify chosen constants.** State the reason or source. A guard
    that only keeps a formula finite usually signals a flawed formula.
    Fix the formula, or mark floating-point guards as numerical
    settings.
3.  **Keep numerical settings out of the result.** Tolerances and caps
    MUST NOT change the output beyond a stated tolerance. Otherwise
    reclassify them.
4.  **Separate definition from method.** State the definition apart from
    the method so methods can change without changing the definition.
5.  **Test changes.** Compare held-out performance before turning a
    fitted or chosen value into a derived one, and record the decision
    with `decision-records`.
