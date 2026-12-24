# Third-party source and modifications

The following contributions are under the [Apache License 2.0](LICENSE-Apache-2.0). The pinned upstream trees are not needed to run the transpiler.

* [Autoform, commit 4170fca5](https://github.com/mbhatt1/autoform/blob/4170fca5a3635a12d0eef8f2e04cc251ea2d52bb/Autoform/Lang/Core/Syntax.lean#L1303). Copyright 2026 Autoform contributors. See [upstream notice](Autoform.NOTICE). The UTF-16 code unit function was adapted into Runtime.lean, made private and changed to use String.data in Lean 4.15. It implements Java String.length for Unicode scalar strings here. The rest of Autoform and its bundled datasets are not included.
* [leanfran, commit e6bf62ec](https://github.com/conao3/lean-leanfran/blob/e6bf62eccca3453b1f82aa8a6b2986353b26c69d/langs/Java/src/main/java/io/github/conao3/leanfran/cli/MethodModel.java). The Python files expressions.py and lower.py port selected binary operators, promotion, conditional, local assignment and statement continuation rules from the Java implementation. Changes include typed Python terms, explicit response and store operations, source locations, and rejecting constructs outside the supported subset. We do not run the upstream compiler, use its proof machinery or include its runtime.

[PastaLean](https://github.com/siddhartha-gadgil/PastaLean/tree/3b3266e267774963667e59f40234c5d81e78ea8d/PastaLean/PyGens) was consulted as an architectural reference for per-node code generation. No Python runtime or generator code from that project is bundled.
