---
name: number-roles
description: Classify every number in an algorithm, model, or configuration as an input, derived value, parameter, hyperparameter, constant, or numerical setting, and prefer derived values to fitted ones. Use when defining or reviewing a model or scoring rule, writing its specification, or deciding whether a number should be fitted, derived, or fixed.
---

# Number roles

Fitted values are hard to explain and invite overfitting, and unexplained
numbers are [magic numbers][magic-number]. Name the kind of every number
before writing or reviewing a definition, using the first row whose test
passes.

| Kind | Role | Test |
| --- | --- | --- |
| Input | Data supplied at run time | Does the caller supply it? |
| Derived value | A formula over inputs and other values | Can it be written as a formula? |
| Parameter | Optimizing an objective on data, the inner fit | Is it fitted to this model's data? |
| Hyperparameter | Configures the fit: a prior's parameter in a Bayesian model ([Gelman et al.][bda]), or a setting selected on held-out data ([Goodfellow et al., §5.3][dl-5-3]) | Does it configure the fit? |
| Numerical setting | The computation method only | Is the result the same, within tolerance, when it changes? |
| Constant | Fixed in the definition, such as the speed of light c, or a published value such as the cosmological constant Λ | Is it fixed regardless of this model's data? |

1.  **Derive before fitting.** If a value has a derivation, such as an
    empirical Bayes estimate from the spread of the data ([Efron and
    Morris][efron-morris]), use it. Keep fitted values to the fewest that the
    evidence supports. A kind names a value's role, not how it is set: a
    hyperparameter estimated by empirical Bayes is still a hyperparameter,
    and the specification states how it is set.
2.  **Justify every constant.** A constant states why it exists or cites its
    source. A constant that only guards against a failure of the formula,
    such as a clip that keeps a logarithm finite, signals that the formula is
    wrong; fix the formula instead.
3.  **Keep numerical settings out of the result.** Tolerances, step limits,
    and iteration caps MUST NOT change the result beyond a stated tolerance.
    If one does, it is part of the definition.
4.  **Separate definition from method.** A specification states what is
    computed apart from how, so that the method can change without changing
    the definition.
5.  **Decide changes by experiment.** Turning a fitted value into a derived
    one changes the model. Compare held-out performance before and after,
    and record the decision with the `decision-records` skill.

[bda]: https://www.stat.columbia.edu/~gelman/book/
[dl-5-3]: https://www.deeplearningbook.org/contents/ml.html
[efron-morris]: https://doi.org/10.1080/01621459.1975.10479864
[magic-number]: https://refactoring.guru/replace-magic-number-with-symbolic-constant
