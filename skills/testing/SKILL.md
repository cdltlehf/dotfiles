---
name: testing
description: Decide whether to write a test or check, which kind it is, and where it belongs. Use before writing a unit, integration, regression, or smoke test, a test entry point, or a throwaway verification script.
---

# Testing

Test only behavior that future changes could break, including fixed defects
([Software Engineering at Google][swe-ch11]), and only as much as reaches the
needed confidence ([Kent Beck][beck]). Coverage guides judgment; it is not a
target ([Google Testing Blog][coverage]).

Name the kind before writing one:

1.  **Throwaway check:** tries an API, like an [XP spike][spike], or checks a
    change once. Keep it outside the repository and delete it after use.
2.  **Kept test** (unit, integration, or regression; [ISTQB][istqb]): pins
    behavior. Prefer extending an existing test; go through the public API at
    the smallest size that covers the behavior.
3.  **Smoke test:** checks that a build or deployment starts. Keep it in CI
    or deployment ([Software Engineering at Google][swe-ch14]).
4.  **Test entry point:** `make check` runs the kept tests without
    installing, and `make installcheck` tests the installed program
    ([GNU][gnu-targets]).

[beck]: https://stackoverflow.com/a/153565
[coverage]: https://testing.googleblog.com/2020/08/code-coverage-best-practices.html
[gnu-targets]: https://www.gnu.org/prep/standards/html_node/Standard-Targets.html
[istqb]: https://glossary.istqb.org/
[spike]: http://www.extremeprogramming.org/rules/spike.html
[swe-ch11]: https://abseil.io/resources/swe-book/html/ch11.html
[swe-ch14]: https://abseil.io/resources/swe-book/html/ch14.html
