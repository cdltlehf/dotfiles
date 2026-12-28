---
name: number-roles
description: Classify every number in an algorithm, model, or configuration as an input, defined constant, derived value, parameter, hyperparameter, chosen constant, or numerical setting, and prefer derived values to fitted or arbitrary ones. Use when defining or reviewing a model, scoring rule, or configuration.
---

# Number roles

Name the role of every number before writing or reviewing a definition.
Rows run from necessary to arbitrary, and each number matches exactly
one test.

| Kind | Role | Test |
| --- | --- | --- |
| Input | Run-time data | Does the caller supply it at run time? |
| Defined constant | Fixed standard such as `c`, `π`, or published `Λ` | Do math, physics, or an external standard fix it? |
| Derived value | Formula output | Do inputs and defined constants alone determine it, with no optimization or manual choice? |
| Parameter | Learned value from the inner fit | Does optimizing the inner objective on training data determine it, iteratively or in closed form? |
| Hyperparameter | Fit control | Does it control capacity, regularization, or a prior instead of the inner objective adapting it? |
| Chosen constant | Policy or threshold such as `0.7` | Do you fix it manually outside the fit, changing the defined output? |
| Numerical setting | Computation detail such as a tolerance or cap | Does changing it leave the defined output unchanged within a stated tolerance? |

1.  **Derive before fitting.** Prefer formulas over fitted or arbitrary
    values when theory or evidence supports it.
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
