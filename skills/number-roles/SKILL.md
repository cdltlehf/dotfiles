---
name: number-roles
description: Classify every number in an algorithm, model, or configuration as an input, defined constant, derived value, parameter, hyperparameter, chosen constant, or numerical setting, and prefer derived values to fitted or arbitrary ones. Use when defining or reviewing a model or scoring rule, writing its specification, or deciding whether a number should be fitted, derived, or fixed.
---

# Number roles

Fitted and arbitrary values are hard to explain and invite overfitting,
and unexplained numbers are [magic numbers][magic-number]. Name the kind
of every number before writing or reviewing a definition. The rows are
ordered from necessary to arbitrary, and each test is mutually exclusive
so that a number matches exactly one row.

| Kind | Role | Test |
| --- | --- | --- |
| Input | Data supplied by the caller at run time | Does the caller supply it at run time? |
| Defined constant | A value fixed by mathematics, physics, or an external standard (such as `c`, `π`, or a published `Λ`) | Is it fixed by definition or an external published standard, independent of this model's data and tuning? |
| Derived value | A value computed by a formula from inputs and defined constants without optimizing an objective | Is it fully determined by inputs and defined constants, with no optimization or manual choice? |
| Parameter | A value fitted to training data by optimizing an objective (the inner fit), iteratively or in closed form | Is it determined by optimizing the inner objective on training data? |
| Hyperparameter | A value that configures the fit outside the inner objective: a prior parameter ([Gelman et al.][bda]) or a setting chosen on held-out data ([Goodfellow et al., §5.3][dl-5-3]) | Does it alter the fitted model by configuring a prior or being selected on held-out data? |
| Chosen constant | A fixed value set by policy, convention, or judgment without fitting (such as a `0.7` threshold) | Is it fixed manually by policy or judgment without fitting, and does it change the defined output? |
| Numerical setting | A computation-method parameter only (such as a solver tolerance or iteration cap) | Does changing it leave the defined output unchanged within a stated tolerance? |

1.  **Derive before fitting.** Replace a fitted or arbitrary value with
    a formula over inputs, defined constants, or data summaries when
    theory or evidence supports it. Keep fitted values to the fewest
    that the evidence justifies. A kind names a value's role, not how it
    is computed: a closed-form solution to the training objective is
    still a parameter, and a setting estimated from data to configure
    the fit is still a hyperparameter.
2.  **Justify every chosen constant.** State why a chosen constant
    exists or cite its source. A constant added only to prevent a
    formula failure, such as clipping a logarithm input, usually signals
    a flawed formula; prefer rewriting the formula, or document the
    guard as a numerical setting if floating-point limits require it.
3.  **Keep numerical settings out of the result.** Tolerances, step
    limits, and iteration caps MUST NOT change the result beyond a
    stated tolerance. If one does, reclassify it as part of the
    definition.
4.  **Separate definition from method.** State what is computed apart
    from how, so that the computation method can change without
    changing the definition.
5.  **Decide changes by experiment.** Turning a fitted or chosen value
    into a derived one changes the model. Compare held-out performance
    before and after, and record the decision with the
    `decision-records` skill.

[bda]: https://www.stat.columbia.edu/~gelman/book/
[dl-5-3]: https://www.deeplearningbook.org/contents/ml.html
[magic-number]: https://refactoring.guru/replace-magic-number-with-symbolic-constant
