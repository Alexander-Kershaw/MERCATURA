# Hardening Increment - Statistical Correctness and Defensive Validation

This document covers the hardening of a few notable weaknesses in the mathematical validation and profiling metadata that were discovered. The rectification of these weaknesses was very important to ensure the statistical correctness of profiled evidence is robust, before going forward with the logical profiling increment which introduces more sophisticated evidence models.

There was three different kinds of correctness that was investigated:

- Computational correctness: given the underlying population, does DuckDB calculate the correct statistics?

- Representational correctness: Can the chosen numerical and metadata types accurately represent the results of the statistical measures?

- Invariant correctness: Do the Pydantic models effectively reject mathematically impossible statistical combinations?

Separating correctness into these distinct subsets was important, particularly given that profiling results are persisted and exchanged between different components of Mercatura, and eventually consumed by AI assisted data engineering systems.

This is a chronological explaination and account of the findings and the resolutions implemented.

## Findings

### Incomplete Frequency Distribution Invariants

In the file `descriptive_schema.py`, the `ScalarFrequencyProfile` dataclass contains four fundamental statistical counts:


| **Symbol** | **Attribute** | **Meaning** | **Mathematical Definition** |
| :--- | :--- | :--- | :--- |
| $N$ | `non_null_count` | Population size | $N = \sum_{i=1}^{D} f_i$ |
| $D$ | `distinct_count` | Number of distinct values | $D = \lvert \{x_1, x_2, \dots, x_D\} \rvert$ |
| $S$ | `singleton_count` | Values occurring exactly once | $S = \sum_{i=1}^{D} \mathbb{I}(f_i = 1)$ |
| $F$ | `max_frequency` | Frequency of the most common value | $F = \max_{1 \le i \le D} f_i$ |


The existing model establishes several useful constraints:

$$1 \leq D \leq N$$

$$0 \leq S \leq D$$

$$1 \leq F \leq N - D + 1$$

$$FD \geq N$$

$$S + 2(D - S) \leq N$$

These are core necessary conditions. However, they are not collectively sufficient to establish that a frequency distribution is possible.

Considering a counterexample which illustrates the importance of making the constraints more robust:

```mermaid
%%{init: {'theme': 'dark'}}%%
flowchart LR
    subgraph Inputs ["Given Parameters"]
        direction TB
        N["<b>Population (N) = 4</b><br/>Total observations required"]
        D["<b>Distinct (D) = 2</b><br/>2 unique values (A & B)"]
        S["<b>Singletons (S) = 2</b><br/>Both values appear once"]
        F["<b>Max Freq. (F) = 2</b><br/>Highest count is 2"]
    end

    subgraph Deduction ["Logical Implication"]
        direction TB
        Implied["<b>Implied Population:</b><br/>A (1) + B (1) = <b>2 observations</b>"]
    end

    subgraph Errors ["Resulting Contradictions"]
        direction TB
        Conflict{{"❌ <b>Population Conflict</b><br/>Required N (4) ≠ Implied N (2)"}}
        Conflict2{{"❌ <b>Frequency Conflict</b><br/>All singletons (count = 1)<br/>means Max Freq. cannot be 2"}}
    end

    %% Connections
    D & S --> Implied
    N & Implied --> Conflict
    S & F -.-> Conflict2

    %% Dark Mode Styling
    style Inputs fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Deduction fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Errors fill:#161b22,stroke:#30363d,color:#c9d1d9

    style N fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style D fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style S fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style F fill:#21262d,stroke:#8b949e,color:#f0f6fc

    style Implied fill:#0d2137,stroke:#58a6ff,stroke-width:1.5px,color:#cae8ff
    style Conflict fill:#3b1219,stroke:#f85149,stroke-width:2px,color:#ffdcd7
    style Conflict2 fill:#3b1219,stroke:#f85149,stroke-width:2px,color:#ffdcd7
```

The previous validation conditions would accept these counts when supplied with entropy of 1 and concentration of 0.5. However this is an invalid population that logically can not exist.

To resolve this, a stronger definition of mathematical invarients had to be derived.

#### Deriving Robust Mathematical Invarients

Consider a frequency distribution:

\[
f_1,f_2,\ldots,f_D
\]

where:
\[
\sum_{i=1}^{D}f_i=N
\]

Exactly \(S\) of these frequencies equal one.

I can therefore partition the population into two groups.

```mermaid
%%{init: {'theme': 'dark'}}%%
flowchart LR
    subgraph SingletonPop ["Singleton Population (S = 3)"]
        direction TB
        S_Vals["<b>3 Distinct Values</b><br/>Each appears 1 time"]
        S_Obs["<b>3 Observations</b><br/>3 × 1 = 3"]
        S_Vals --> S_Obs
    end

    subgraph RepeatedPop ["Repeated Population (R = 3)"]
        direction TB
        R_Vals["<b>3 Distinct Values</b><br/>Avg. 3 appearances each"]
        R_Obs["<b>9 Observations</b><br/>Total count = 9"]
        R_Vals --> R_Obs
    end

    subgraph Totals ["Combined Population Summary"]
        direction TB
        Total_D["<b>Total Distinct (D) = 6</b><br/>3 singleton + 3 repeated values"]
        Total_N["<b>Total Population (N) = 12</b><br/>3 + 9 observations"]
    end

    %% Connections
    S_Vals & R_Vals --> Total_D
    S_Obs & R_Obs --> Total_N

    %% Dark Mode Styling
    style SingletonPop fill:#161b22,stroke:#30363d,color:#c9d1d9
    style RepeatedPop fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Totals fill:#0d2137,stroke:#58a6ff,stroke-width:1.5px,color:#cae8ff

    style S_Vals fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style S_Obs fill:#1b2a21,stroke:#3fb950,color:#aff5b4
    style R_Vals fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style R_Obs fill:#272115,stroke:#d29922,color:#f8e3a1
    style Total_D fill:#162b44,stroke:#58a6ff,color:#cae8ff
    style Total_N fill:#162b44,stroke:#58a6ff,color:#cae8ff
```

Defining:

\[
R=D-S
\]

as the number of repeated distinct values, and:
\[
M=N-S
\]

as the number of observations belonging to those repeated values.

**A number of cases emerge:**

---

#### **Case A — No repeated values**

When:
\[
R=0
\]

every distinct value is a singleton.

Consequently:
\[
N=D=S,\qquad F=1
\]

Anything else must be rejected.

---

#### **Case B — Repeated values exist**

When:
\[
R>0
\]

the maximum frequency must be at least two.

Every repeated value occurs at most \(F\) times. 

Therefore:
\[
M\leq RF
\]

---

Furthermore, at least one value must actually attain \(F\), because \(F\) is the observed maximum.

The remaining \(R-1\) repeated values must each occur at least twice.

Therefore:
\[
M\geq F+2(R-1)
\]

Combining these gives a stronger feasibility constraint:
\[
\boxed{F+2(R-1)\leq M\leq RF}
\]

This establishes that the four integer frequency counts can coexist in a possible distribution. It does not prove that the supplied entropy and concentration were calculated from that same distribution.

---

#### Strenghening Scalar Validation

I established a new development branch `fix/profiling-statistical-invariants` and enriched the existing `src/mercatura/profiling/descriptive_schema.py` implementation, augmenting the `ScalarFrequencyProfile` dataclass and its `validate_statistics()` method with the more robust statistical constraint:

```python
repeated_distinct_count: int = d - s
        repeated_population: int = n - s

        if repeated_distinct_count == 0:
            if n != s or f != 1:
                raise ValueError("all singleton distribution cannot explain population")

        else:
            if f < 2:
                raise ValueError("repeated values require a maximum frequency of at least 2")

            minimum_repeat_population: int = f + 2 * (repeated_distinct_count - 1)
            maximum_repeat_population: int = f * repeated_distinct_count

            if not minimum_repeat_population <= repeated_population <= maximum_repeat_population:
                raise ValueError(
                    "repeated population is inconsistent with maximum frequency counts"
                )
```

The above was inserted with the existing mathematical contraints.

Enrichment of the existing regression tests in `tests/unit/profiling/test_descriptive.py` was done to accomodate this change.

Specifically, a parameterised test, `test_scalar_model_rejects_inconsistent_evidence` was expanded by adding three additional test case to the existing parameterisation. The final parameterisation was:

```python
@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"non_null_count": 0}, "invalid empty scalar distribution"),
        ({"distinct_count": 0}, "invalid distinct count"),
        ({"distinct_count": 5}, "invalid distinct count"),
        ({"singleton_count": 3}, "invalid singleton count"),
        ({"max_frequency": 4}, "invalid maximum frequency"),
        ({"max_frequency": 1}, "maximum frequency cannot explain population"),
        ({"distinct_count": 3}, "singleton counts cannot explain population"),
        ({"entropy_bits": None}, "non-empty distribution requires statistics"),
        ({"entropy_bits": 2.0}, "entropy exceeds theoretical maximum"),
        ({"concentration": 0.1}, "concentration below theoretical minimum"),
        (
            {
                "non_null_count": 4,
                "distinct_count": 2,
                "singleton_count": 2,
                "max_frequency": 2,
            },
            "all singleton distribution cannot explain population",
        ),
        (
            {
                "non_null_count": 8,
                "distinct_count": 4,
                "singleton_count": 2,
                "max_frequency": 2,
            },
            "repeated population is inconsistent with maximum frequency counts",
        ),
        (
            {
                "non_null_count": 7,
                "distinct_count": 4,
                "singleton_count": 1,
                "max_frequency": 4,
            },
            "repeated population is inconsistent with maximum frequency counts",
        ),
    ],
)
```


| **Test** | **Defect detected** | **Mathematical Condition (Contradiction)** |
| :--- | :--- | :--- |
| All-singleton contradiction | More observations than singleton values can explain | $S = D \text{ and } N > D$ |
| Repeated population upper bound | Insufficient maximum frequency to accommodate all repeated observations | $N - S > F(D - S)$ |
| Repeated population lower bound | Insufficient observations for the stated maximum frequency to coexist with other repeated values | $N - S < F + 2(D - S - 1)$ |

---

### Numerical Precision Issues

An issue was detected with the SQL definition used for extrating numeric statistics, `NUMERIC_STATISTICS_SQL`.

The numerical profiling policy restricts integers to these bounds:

\[
-(2^{53}-1)\leq x\leq 2^{53}-1
\]

This boundary is suitable for converting integers to IEEE 754 double precision flouting point values. However, it was found that the exact representation of individual inputs does not guarantee exact representation of statistics derived from those inputs.

For instance, consider the following:

\[
x_1=9007199254740990
\]

\[
x_2=9007199254740991
\]

Both integers can be represented exactly as doubles.

Their mathematical mean, however, is:
\[
\mu=9007199254740990.5
\]

This cannot be represented exactly as a double.


```mermaid
%%{init: {'theme': 'dark'}}%%
flowchart LR
    subgraph Endpoints ["Adjacent Representable Endpoints"]
        direction TB
        Lower["<b>Lower Endpoint (x)</b><br/>✅ Exact binary float<br/>(e.g., 1.0)"]
        Upper["<b>Upper Endpoint (x + ε)</b><br/>✅ Next adjacent float<br/>(e.g., 1.0 + 2⁻⁵²)"]
    end

    subgraph Midpoint ["Exact Midpoint Calculation"]
        direction TB
        Mid["<b>Exact Midpoint: x + (ε / 2)</b><br/>Requires 1 extra bit of precision<br/>(e.g., 1.0 + 2⁻⁵³)"]
    end

    subgraph Outcome ["Floating-Point Result"]
        direction TB
        Gap{{"❌ <b>Unrepresentable</b><br/>Falls strictly between<br/>adjacent grid points"}}
        Round["<b>Rounding Applied</b><br/>Snaps to x or x + ε<br/>(Round-to-nearest-even)"]
    end

    %% Connections
    Lower & Upper --> Mid
    Mid --> Gap
    Gap -.-> Round

    %% Dark Mode Styling
    style Endpoints fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Midpoint fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Outcome fill:#161b22,stroke:#30363d,color:#c9d1d9

    style Lower fill:#1b2a21,stroke:#3fb950,color:#aff5b4
    style Upper fill:#1b2a21,stroke:#3fb950,color:#aff5b4
    style Mid fill:#0d2137,stroke:#58a6ff,color:#cae8ff
    style Gap fill:#3b1219,stroke:#f85149,stroke-width:2px,color:#ffdcd7
    style Round fill:#272115,stroke:#d29922,color:#f8e3a1
```

The issue of the exact mathematical mean not being representable of a double propagates directly into calculations based on means, including the standardised third and fourth moments used in statistical measures:

\[
\gamma_1=
\frac{1}{N}\sum_{i=1}^{N}
\left(\frac{x_i-\mu}{\sigma}\right)^3
\]

\[
\gamma_2=
\frac{1}{N}\sum_{i=1}^{N}
\left(\frac{x_i-\mu}{\sigma}\right)^4-3
\]

An inaccurate mean tend to distort skewness and excess kurtosis, particularly when the population has a large absolute magnitude but very small variance.

The existing safe integer boundary tests use single observation populations. They establish input representability but do not investigate this problem directly.

The following experiment on numerical stability was executed:

```python
from decimal import Decimal

import duckdb

from mercatura.profiling.descriptive import (
    NUMERIC_STATISTICS_SQL,
)

populations = {
    "small_values": [0, 1],
    "medium_offset": [10**9, 10**9 + 1],
    "large_offset": [10**15, 10**15 + 1],
    "safe_integer_boundary": [
        2**53 - 2,
        2**53 - 1,
    ],
    "reversed_boundary": [
        2**53 - 1,
        2**53 - 2,
    ],
}

for name, values in populations.items():
    with duckdb.connect(":memory:") as con:
        con.execute("CREATE TEMP TABLE profile_records (json JSON)")

        con.executemany(
            "INSERT INTO profile_records VALUES (?)",
            [(f'{{"value": {v}}}',) for v in values],
        )

        result = con.execute(
            NUMERIC_STATISTICS_SQL,
            ["/value", "/value"],
        ).fetchone()

        if result is None:
            raise RuntimeError("No statistical result")

        exact_mean = sum(Decimal(v) for v in values) / Decimal(len(values))

        print(f"\n{name}")
        print("-" * 50)
        print(f"Input:           {values}")
        print(f"Exact mean:      {exact_mean}")
        print(f"DuckDB mean:     {result[3]}")
        print(f"Variance:        {result[4]}")
        print(f"Std deviation:   {result[5]}")
        print(f"Skewness:        {result[10]}")
        print(f"Excess kurtosis: {result[11]}")
```

**Expected Results:**

For any population consisting of two consecutive integers:

$$X = \{a, a+1\}$$

the true population statistics are:

| **Statistic** | **Formula** | **Expected Result** |
| :--- | :--- | :--- |
| Mean | $\mu = \frac{1}{N}\sum x_i$ | $a + 0.5$ |
| Population variance | $\sigma^2 = \frac{1}{N}\sum (x_i - \mu)^2$ | $0.25$ |
| Population standard deviation | $\sigma = \sqrt{\sigma^2}$ | $0.5$ |
| Population skewness | $\gamma_1 = \frac{1}{N}\sum \left(\frac{x_i - \mu}{\sigma}\right)^3$ | $0$ |
| Population excess kurtosis | $\gamma_2 = \frac{1}{N}\sum \left(\frac{x_i - \mu}{\sigma}\right)^4 - 3$ | $-2$ |

The statistics, other than the means, are expected to be invarient under translation. Generally, for a constant \(c\):
\[
\operatorname{Var}(X+c)=\operatorname{Var}(X)
\]

\[
\operatorname{Skew}(X+c)=\operatorname{Skew}(X)
\]

\[
\operatorname{Kurt}(X+c)=\operatorname{Kurt}(X)
\]

Between two populations, A and B, there should be the same spread and distribution shape.

This is known as a metamorphic test, where instead of testing only a known output against another known output, the test determines whether a transformation of the inputs produces the mathematically required transformations of the outputs.

#### Result of Numerical Stability Experiment


| **Statistic** | **Mathematical reference** | **Boundary** | **Reversed boundary** |
| :--- | :--- | :--- | :--- |
| Variance | $0.25$ | $0.50$ | $0.00$ |
| Standard deviation | $0.50$ | $0.707107$ ($\frac{1}{\sqrt{2}}$) | $0.00$ |
| Skewness | $0.00$ | $1.414214$ ($\sqrt{2}$) | Undefined |
| Excess kurtosis | $-2.00$ | $-1.00$ | Undefined |
| Variance relative error | $0\%$ | $+100\%$ | $-100\%$ |

The result of the experiment exposed three distinct numerical properties that the implementation failed to preserve near the integer boundary:

- Translational invarience: a shift in every observation by the same fixed constant changes the measures of dispersion and the distribution shape.

- Permutational invariance: a change in the order of observations changes the calculated variance measure.

- Non-degeneracy: a non-constant population is incorrectly classified as having zero variance.

This presenting a number of issues that needed correcting.

The core issue was not that the input integers could not be representent, as both are representable in binary64. The true issue lay with the intermediate quantities that are required for statistical calculations. These intermediate quantities are simply not able to be accurately represented at the current magnitude.

As the magnitude of a number increases, the effective distance between adjacent representable floating point values also increases.

For conventional binary64 values, the specing within a binary exponent interval is:

\[
\operatorname{ULP}(x)
=2^{\lfloor\log_2|x|\rfloor-52}
\]

At the safe integer boundary, the spacing is one.

Consequently, the mathematical mean:
\[
\mu=9007199254740990.5
\]

must be rounded.

---

Another key outcome of the experiment was that reversing the population impacted the variance. This is consistent evidence that rounding errors are causing issues. This can happen since not all variance algorithms are the same, and have rounding error quirks, such as in Welford's algorithm. Welford's algorithm is what DuckDB uses, hence this issue.

Welford's algorithm updates a running mean and a sum of squared deviations:
\[
\delta=x_n-\mu_{n-1}
\]

\[
\mu_n=\mu_{n-1}+\frac{\delta}{n}
\]

\[
M_{2,n}=M_{2,n-1}+\delta(x_n-\mu_n)
\]

Consider what happens when the updated mean rounds to the smaller integer, then the issue becomes apparent.

```mermaid
%%{init: {'theme': 'dark'}}%%
flowchart LR
    subgraph Inputs ["Representable Inputs (IEEE 754 float64)"]
        direction TB
        ValA["<b>A = 2⁵³ − 2</b><br/>Even integer (ULP = 2)"]
        ValB["<b>B = A + 1 = 2⁵³ − 1</b><br/>Adjacent integer"]
        Note["Exact midpoint (A + 0.5)<br/>is unrepresentable; rounds to A"]
        ValA & ValB --- Note
    end

    subgraph Forward ["Forward Order: [A, B]"]
        direction TB
        F_D["<b>δ = B − μ₁ = 1</b>"]
        F_M["<b>μ₂ = A + 0.5 ≈ A</b><br/>(Rounds to nearest even)"]
        F_M2["<b>M₂ = δ(B − μ₂)</b><br/>1 × (B − A) = 1"]
        F_Var["<b>σ² = 1 / 2 = 0.50</b><br/>❌ Overestimates by +0.25"]
        F_D --> F_M --> F_M2 --> F_Var
    end

    subgraph Reversed ["Reversed Order: [B, A]"]
        direction TB
        R_D["<b>δ = A − μ₁ = −1</b>"]
        R_M["<b>μ₂ = B − 0.5 ≈ A</b><br/>(Rounds to nearest even)"]
        R_M2["<b>M₂ = δ(A − μ₂)</b><br/>−1 × (A − A) = 0"]
        R_Var["<b>σ² = 0 / 2 = 0.00</b><br/>❌ Underestimates by −0.25"]
        R_D --> R_M --> R_M2 --> R_Var
    end

    subgraph Truth ["Exact Mathematical Result"]
        direction TB
        Exact["<b>True Variance (σ²)</b><br/>((−0.5)² + (0.5)²) / 2<br/>✅ <b>0.25</b>"]
    end

    %% Connections
    Inputs --> Forward
    Inputs --> Reversed
    F_Var & R_Var -.->|Order-dependent error| Exact

    %% Dark Mode Styling
    style Inputs fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Forward fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Reversed fill:#161b22,stroke:#30363d,color:#c9d1d9
    style Truth fill:#1b2a21,stroke:#3fb950,stroke-width:1.5px,color:#aff5b4

    style ValA fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style ValB fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style Note fill:#0d2137,stroke:#58a6ff,color:#cae8ff

    style F_D fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style F_M fill:#272115,stroke:#d29922,color:#f8e3a1
    style F_M2 fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style F_Var fill:#3b1219,stroke:#f85149,stroke-width:1.5px,color:#ffdcd7

    style R_D fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style R_M fill:#272115,stroke:#d29922,color:#f8e3a1
    style R_M2 fill:#21262d,stroke:#8b949e,color:#f0f6fc
    style R_Var fill:#3b1219,stroke:#f85149,stroke-width:1.5px,color:#ffdcd7

    style Exact fill:#163322,stroke:#3fb950,color:#aff5b4
```

This illustrates that an algorithm such as Welford's algorithm can be generally numerically stable, but is not necessarily immune to a floating point precision problem.

#### Implementing the Correction

A number of corrections were considered, each with their advantages and disadvantages:


| **Approach** | **Advantage** | **Disadvantage** | **Mathematical / Numerical Mechanism** |
| :--- | :--- | :--- | :--- |
| Restrict supported integers further | Simple | Arbitrary restriction on valid source values | Bounds $\lvert x_i \rvert \leq 2^{26}$ so $x_i^2$ remains exact in IEEE-754 `float64` ($53$-bit significand) |
| Use arbitrary-precision Python arithmetic | Greater numerical control | Higher computational and implementation costs | Evaluates sums with arbitrary bit-width $p \gg 53$ (e.g., `decimal.Decimal`), reducing rounding error $\epsilon \to 0$ |
| Use compensated summation alone | Improves aggregation accuracy | Cannot represent an inherently unrepresentable absolute mean | Tracks running rounding error $c$ (e.g., Kahan summation: $\sum x_i + c$), but $\hat{\mu} = \operatorname{fl}(\mu)$ still loses low-order bits |
| Centre the population before calculation | Preserves small differences between large values | Requires careful handling of coordinate systems | Shifts $y_i = x_i - x_0$ so $\sigma^2(X) = \sigma^2(Y)$, avoiding catastrophic cancellation in $(x_i - \mu)^2$ |
| Use exact rational arithmetic | Eliminates all rounding and representation error | High memory overhead and slow execution for large $N$ | Computes exact fractions $\frac{p}{q} \in \mathbb{Q}$ (e.g., `fractions.Fraction`) before a single final cast to `float` |

To avoid redoing a significant portion of the implementation, and to preserve the current DuckDB architecture, integer centering followed by floating point statistical computation was introduced.

**The mathematical rationale behind this is as follows:**

Choosing an integer origin \(c\), and define:
\[
y_i=x_i-c
\]

Then:
\[
\mu_X=c+\mu_Y
\]

\[
\operatorname{Var}(X)=\operatorname{Var}(Y)
\]

Similarly:
\[
\operatorname{Skew}(X)=\operatorname{Skew}(Y)
\]

\[
\operatorname{Kurt}(X)=\operatorname{Kurt}(Y)
\]

This allows calculation of central moments in a coordinate system where the observations are smaller.

The origin was chosen using the integer midpoint of the population's minimum and maximum:

\[
c=\left\lfloor\frac{x_{\min}+x_{\max}}{2}\right\rfloor
\]

An integer midpoint minimises the maximum absolute distance from the origin, up to integer rounding.

Importantly, subtraction must occur before converting to floating point, so the flow is as follows:

```mermaid
---
config:
  theme: dark
---
flowchart TD
    subgraph Preparation ["1. Exact Integer Preparation"]
        A([Source integer]) -->|Raw int64| B(Integer subtraction)
        B -->|Zero-mean offset| C[(Centred integer)]
    end

    subgraph Precision ["2. Floating-Point Promotion"]
        D[[DOUBLE conversion]]
    end

    subgraph Computation ["3. Statistical Evaluation"]
        E([Statistical calculations])
    end

    %% Cross-stage connections
    C -->|Exact delta| D
    D -->|IEEE 754 float64| E

    %% Dark-mode friendly accent classes
    classDef inputNode fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff
    classDef dataNode fill:#0c4a6e,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef processNode fill:#1e293b,stroke:#94a3b8,stroke-width:1.5px,color:#f8fafc
    classDef outputNode fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    class A inputNode
    class C dataNode
    class B,D processNode
    class E outputNode

    %% Subtle dark styling for subgraph containers
    style Preparation fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Precision fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Computation fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
```

DuckDB provides `FAVG` which uses compensated summation to improve floating point averaging. This was used and remained subject to floating point limitations and ordering effects. 

The improved `NUMERIC_STATISTIC_SQL` implementation was as follows:

```sql
WITH integer_values AS MATERIALIZED (
    SELECT
        TRY_CAST(
            json_extract_string(json, ?)
            AS BIGINT
        ) AS integer_value

    FROM profile_records

    WHERE json_type(json, ?) IN (
        'BIGINT',
        'UBIGINT'
    )
),

valid_integers AS MATERIALIZED (
    SELECT
        CASE
            WHEN integer_value BETWEEN
                -9007199254740991
                AND 9007199254740991
            THEN integer_value
            ELSE NULL
        END AS integer_value

    FROM integer_values
),

origin AS (
    SELECT
        (
            MIN(integer_value)
            + MAX(integer_value)
        ) // 2 AS c

    FROM valid_integers
),

numeric_values AS MATERIALIZED (
    SELECT
        integer_value::DOUBLE AS x,
        (integer_value - c)::DOUBLE AS y

    FROM valid_integers
    CROSS JOIN origin
),

statistics AS (
    SELECT
        COUNT(x) AS n,
        MIN(x) AS minimum,
        MAX(x) AS maximum,

        FAVG(y) AS mean_offset,

        QUANTILE_CONT(x, 0.25) AS q1,
        QUANTILE_CONT(x, 0.50) AS median_value,
        QUANTILE_CONT(x, 0.75) AS q3,
        QUANTILE_CONT(x, 0.95) AS p95

    FROM numeric_values
),

dispersion AS (
    SELECT
        FAVG(
            POWER(
                y - s.mean_offset,
                2
            )
        ) AS variance_value

    FROM numeric_values
    CROSS JOIN statistics AS s
),

scale AS (
    SELECT
        variance_value,
        SQRT(variance_value) AS stddev_value

    FROM dispersion
),

higher_moments AS (
    SELECT
        FAVG(
            POWER(
                (y - s.mean_offset)
                / NULLIF(v.stddev_value, 0),
                3
            )
        ) AS skewness,

        FAVG(
            POWER(
                (y - s.mean_offset)
                / NULLIF(v.stddev_value, 0),
                4
            )
        ) - 3 AS excess_kurtosis,

        COUNT(*) FILTER (
            WHERE x < s.q1 - 1.5 * (s.q3 - s.q1)
        ) AS lower_outliers,

        COUNT(*) FILTER (
            WHERE x > s.q3 + 1.5 * (s.q3 - s.q1)
        ) AS upper_outliers

    FROM numeric_values
    CROSS JOIN statistics AS s
    CROSS JOIN scale AS v
)

SELECT
    s.n,
    s.minimum,
    s.maximum,
    o.c::DOUBLE + s.mean_offset AS mean_value,
    v.variance_value,
    v.stddev_value,
    s.q1,
    s.median_value,
    s.q3,
    s.p95,
    m.skewness,
    m.excess_kurtosis,
    m.lower_outliers,
    m.upper_outliers

FROM statistics AS s
CROSS JOIN origin AS o
CROSS JOIN scale AS v
CROSS JOIN higher_moments AS m
```

**Key Changes:**


| **CTE** | **Responsibility** | **Mathematical Formulation** |
| :--- | :--- | :--- |
| `integer_values` | Extract integer representations | $x_i \in \mathbb{Z}$ for $i = 1, \dots, N$ |
| `valid_integers` | Enforce supported integer boundaries | $x_{\min} \leq x_i \leq x_{\max}$ |
| `origin` | Calculate the integer midpoint | $x_0 = \left\lfloor \frac{\min(X) + \max(X)}{2} \right\rfloor$ |
| `numeric_values` | Create absolute and centred representations | $y_i = x_i - x_0$ |
| `statistics` | Calculate the centred mean and existing location statistics | $\mu_y = \frac{1}{N}\sum_{i=1}^{N} y_i, \quad \mu_x = x_0 + \mu_y$ |
| `dispersion` | Calculate the mean squared centred residual | $\sigma^2 = \frac{1}{N}\sum_{i=1}^{N} (y_i - \mu_y)^2$ |
| `scale` | Derive standard deviation | $\sigma = \sqrt{\sigma^2}$ |
| `higher_moments` | Calculate skewness, kurtosis and existing outlier counts | $\gamma_1 = \frac{1}{N}\sum_{i=1}^{N}\left(\frac{y_i - \mu_y}{\sigma}\right)^3, \quad \gamma_2 = \frac{1}{N}\sum_{i=1}^{N}\left(\frac{y_i - \mu_y}{\sigma}\right)^4 - 3$ |


The variance was originally calculating with `VAR_POP(x)` directly on the floating point values. This improvement included explicit calculation (a centered two-pass calculation):

\[
\mu_Y=\frac{1}{N}\sum_{i=1}^{N}y_i
\]

\[
\sigma^2=\frac{1}{N}
\sum_{i=1}^{N}(y_i-\mu_Y)^2
\]

Although the execution cost is higher, this is an acceptable trade off for improving the correctness of this vital component of the source profiling and discovery system.

#### Issue on Quantile Precision

Another issue that was noticed was that on quantile precision. For the boundary population, the true quantiles are:


| **Statistic** | **Exact mathematical value** | **Formula / Power-of-Two Form ($a = 2^{53} - 2$)** |
| :--- | :--- | :--- |
| Q1 | $9007199254740990.25$ | $a + 0.25 = 2^{53} - 1.75$ |
| Median | $9007199254740990.50$ | $a + 0.50 = 2^{53} - 1.50$ |
| Q3 | $9007199254740990.75$ | $a + 0.75 = 2^{53} - 1.25$ |
| P95 | $9007199254740990.95$ | $a + 0.95 = 2^{53} - 1.05$ |
| IQR | $0.50$ | $Q_3 - Q_1 = 0.50$ |
| Lower Tukey fence | $9007199254740989.50$ | $Q_1 - 1.5 \times \text{IQR} = 2^{53} - 2.50$ |
| Upper Tukey fence | $9007199254740991.50$ | $Q_3 + 1.5 \times \text{IQR} = 2^{53} - 0.50$ |

The issue is that none of those fractional absolute quantile (or any) locations could be faithfully represented as a double at that magnitude.

Quantiles were stored as `float` in the `NumericSummary` dataclass, and derives interquartile ranges from those floats.

This exposed the issue where, even if the quantiles are calculated correctly in centered cooodinates, the reconstruction of the rounded absolute quantiles before calculating the IQR would end up negatively impacting accuracy again.

#### Numerical Stability Results

The centered two-pass calculation successfully corrected the variance, skewness, and kurtosis defects that were exposed. But, the experiment further confirmed the second correctness defect encompassing quantiles and outlier detection.

The revised algorithm returns the correct variance of $0.25$, standard deviation of $0.5$, skewness of $0$ and excess kurtosis of $-2$ for every consecutive-integer population tested.

| **Population** | **Variance ($\sigma^2$)** | **Std. deviation ($\sigma$)** | **Skewness ($\gamma_1$)** | **Excess kurtosis ($\gamma_2$)** |
| :--- | :---: | :---: | :---: | :---: |
| Small | $0.25$ | $0.5$ | $0$ | $-2$ |
| Medium offset | $0.25$ | $0.5$ | $0$ | $-2$ |
| Large offset | $0.25$ | $0.5$ | $0$ | $-2$ |
| Positive boundary | $0.25$ | $0.5$ | $0$ | $-2$ |
| Reversed boundary | $0.25$ | $0.5$ | $0$ | $-2$ |
| Negative boundary | $0.25$ | $0.5$ | $0$ | $-2$ |

Another experiment produced accurate variance within binary64 precision. The absolute variance error was 1, despite the variance itself being
\(8.113\times10^{31}\). That is an insignificant rounding error, rather than a material statistical failure. 

Importantly, the results confirmed the quantile precision defect. At the positive boundary, the IQR collapsed to zero, and at the negative boundary, the IQR doubled to one. This represented a 100% relative error.

More importantly, the positive boundary calculation falsely identified the larger observation as an outlier, producing an outlier rate of 50% for a population whose correct outlier rate was zero.

This is not as simple as a display or serialisation issue. There was potential for significant affects on the semantic interpretation of the source population and could eventually generate false data quality findings if not corrected.

#### Quantile Interpolation and Outlier Classification

To address this I distinguished between statistics that could be computed exactly within the supported integer domain, and statistics that inherently require some degree of approximation.

This table describes the proposed representation given this key distinction:


| **Statistic** | **Proposed representation** | **Mathematical Domain / Formulation** |
| :--- | :--- | :--- |
| Population counts | Integer, exact | $N, D, S, F \in \mathbb{Z}_{\ge 0}$ |
| Minimum and maximum | Exactly representable within the supported integer domain | $\min(X), \max(X) \in [x_{\min}, x_{\max}] \subset \mathbb{Z}$ |
| Mean | Binary64 approximation | $\hat{\mu} = \operatorname{fl}_{64}\!\left(x_0 + \frac{1}{N}\sum_{i=1}^{N} (x_i - x_0)\right) \in \mathbb{F}_{64}$ |
| Variance and standard deviation | Numerically stabilised binary64 | $\hat{\sigma}^2 = \operatorname{fl}_{64}\!\left(\frac{1}{N}\sum_{i=1}^{N} (y_i - \mu_y)^2\right), \quad \hat{\sigma} = \sqrt{\hat{\sigma}^2} \in \mathbb{F}_{64}$ |
| Skewness and kurtosis | Numerically stabilised binary64 | $\hat{\gamma}_1 = \frac{1}{N}\sum_{i=1}^{N} \left(\frac{y_i - \mu_y}{\sigma}\right)^3, \quad \hat{\gamma}_2 = \frac{1}{N}\sum_{i=1}^{N} \left(\frac{y_i - \mu_y}{\sigma}\right)^4 - 3 \in \mathbb{F}_{64}$ |
| Q1, median, Q3 and P95 | Exact fixed-point decimal | $Q_p \in \mathbb{D}_2 = \left\{ \frac{k}{10^2} : k \in \mathbb{Z} \right\}$ |
| Interquartile range | Exact decimal | $\text{IQR} = Q_3 - Q_1 \in \mathbb{D}_2$ |
| Tukey fences | Exact decimal | $L = Q_1 - 1.5 \cdot \text{IQR}, \quad U = Q_3 + 1.5 \cdot \text{IQR} \in \mathbb{D}_3$ |
| Outlier counts | Exact integer comparisons | $C_{\text{low}} = \sum_{i=1}^{N} \mathbb{I}(x_i < L), \quad C_{\text{high}} = \sum_{i=1}^{N} \mathbb{I}(x_i > U) \in \mathbb{Z}_{\ge 0}$ |


The distinction is preferable to trying to force every single statistic into a singular numerical representation. Furthermore, it was important not to introduce arbitary precision arithmatic throughout the entire engine, blowing up complexity. The current numerical profiling policy supported integers and the four quantiles had fixed probabilities. 

The calculation of quantiles in centered coordinates was considered. However, centering is effective for narrowly distributed populations with large magnitudes. But, for a wider domain, these wider distributions should also be accommodated.

It was important to consider that even a centered interpolation can also encounter the familiar floating point rounding issue. Similarly, changing SQL input types to `DECIMAL` does not sufficiently evidence that every intermediate interpolation operation will be exact.

Thankfully, DuckDB supports exact fixed point addition, subtraction, and multiplication, but decimal division can produce floating point results.

Therefore, the final choice was to use integer order statistics with exact fixed point interpolation.

#### Exact Quantile Calculation

The existing `QUANTILE_CONT` implementation used to Hyndman-Fan Type 7 quantile definition, and this was preserved as opposed to introducing a completely different statistical convention for quantiles.

Given an ordered population:
\[
x_{(0)},x_{(1)},\ldots,x_{(N-1)}
\]

For a quantile probability \(p\):
\[
h=(N-1)p
\]

\[
j=\lfloor h\rfloor
\]

\[
g=h-j
\]

The interpolated quantile is:
\[
Q(p)=(1-g)x_{(j)}+gx_{(j+1)}
\]

When the interpolation weight is zero, only the lower endpoint is required.

Now consider the particular probabilities being supported:
\[
p\in
\left\{
\frac{25}{100},
\frac{50}{100},
\frac{75}{100},
\frac{95}{100}
\right\}
\]

We can represent every probability using an integer numerator \(P\) and a fixed denominator of 100.

Define:
\[
K=(N-1)P
\]

Using integer division and the modulo operator:
\[
j=K\operatorname{div}100
\]

\[
r=K\bmod100
\]

Then:
\[
\boxed{
100Q=(100-r)x_{(j)}+rx_{(\lceil h\rceil)}
}
\]

The right hand side consists entirely of integer operations.

This means that our four quantiles can be represented exactly using no more than two decimal places, irrespective of the magnitude of the supported integer observations.

For Tukey fences, we require at most three decimal places because the IQR is multiplied by 1.5.

#### Correction to the Statistical Execution Engine

`NUMERIC_STATISTIC_SQL` was replaced with the following implementation that retains the centered moment calculations, and adds exact quantile interpolation:

```sql
WITH integer_values AS MATERIALIZED (
    SELECT
        TRY_CAST(
            json_extract_string(json, ?)
            AS BIGINT
        ) AS integer_value

    FROM profile_records

    WHERE json_type(json, ?) IN (
        'BIGINT',
        'UBIGINT'
    )
),

valid_integers AS MATERIALIZED (
    SELECT
        CASE
            WHEN integer_value BETWEEN
                -9007199254740991
                AND 9007199254740991
            THEN integer_value
            ELSE NULL
        END AS integer_value

    FROM integer_values
),

origin AS (
    SELECT
        (
            MIN(integer_value)
            + MAX(integer_value)
        ) // 2 AS c

    FROM valid_integers
),

numeric_values AS MATERIALIZED (
    SELECT
        integer_value,
        integer_value::DOUBLE AS x,
        (integer_value - c)::DOUBLE AS y

    FROM valid_integers
    CROSS JOIN origin
),

statistics AS (
    SELECT
        COUNT(x) AS n,
        MIN(x) AS minimum,
        MAX(x) AS maximum,
        FAVG(y) AS mean_offset

    FROM numeric_values
),

dispersion AS (
    SELECT
        FAVG(
            POWER(y - s.mean_offset, 2)
        ) AS variance_value

    FROM numeric_values
    CROSS JOIN statistics AS s
),

scale AS (
    SELECT
        variance_value,
        SQRT(variance_value) AS stddev_value

    FROM dispersion
),

ranked_values AS MATERIALIZED (
    SELECT
        integer_value,

        ROW_NUMBER() OVER (
            ORDER BY integer_value
        ) - 1 AS rank_index

    FROM valid_integers

    WHERE integer_value IS NOT NULL
),

quantile_positions AS (
    SELECT
        p,
        (n - 1)::HUGEINT * p AS rank_numerator

    FROM statistics

    CROSS JOIN (
        VALUES (25), (50), (75), (95)
    ) AS probabilities(p)

    WHERE n > 0
),

quantile_ranks AS (
    SELECT
        p,

        rank_numerator // 100 AS lower_rank,

        (rank_numerator + 99) // 100
            AS upper_rank,

        rank_numerator % 100
            AS remainder

    FROM quantile_positions
),

quantile_endpoints AS (
    SELECT
        q.p,
        q.remainder,

        MAX(r.integer_value) FILTER (
            WHERE r.rank_index = q.lower_rank
        ) AS lower_value,

        MAX(r.integer_value) FILTER (
            WHERE r.rank_index = q.upper_rank
        ) AS upper_value

    FROM quantile_ranks AS q

    INNER JOIN ranked_values AS r
        ON r.rank_index = q.lower_rank
        OR r.rank_index = q.upper_rank

    GROUP BY
        q.p,
        q.remainder
),

scaled_quantiles AS (
    SELECT
        p,

        (100 - remainder)
            * lower_value::HUGEINT
        + remainder
            * upper_value::HUGEINT

            AS quantile_100

    FROM quantile_endpoints
),

quantiles AS (
    SELECT
        MAX(quantile_100) FILTER (
            WHERE p = 25
        ) AS q1_100,

        MAX(quantile_100) FILTER (
            WHERE p = 50
        ) AS median_100,

        MAX(quantile_100) FILTER (
            WHERE p = 75
        ) AS q3_100,

        MAX(quantile_100) FILTER (
            WHERE p = 95
        ) AS p95_100

    FROM scaled_quantiles
),

higher_moments AS (
    SELECT
        FAVG(
            POWER(
                (y - s.mean_offset)
                / NULLIF(v.stddev_value, 0),
                3
            )
        ) AS skewness,

        FAVG(
            POWER(
                (y - s.mean_offset)
                / NULLIF(v.stddev_value, 0),
                4
            )
        ) - 3 AS excess_kurtosis,

        COUNT(*) FILTER (
            WHERE integer_value::HUGEINT * 200
                < 2 * q.q1_100
                - 3 * (q.q3_100 - q.q1_100)
        ) AS lower_outliers,

        COUNT(*) FILTER (
            WHERE integer_value::HUGEINT * 200
                > 2 * q.q3_100
                + 3 * (q.q3_100 - q.q1_100)
        ) AS upper_outliers

    FROM numeric_values

    CROSS JOIN statistics AS s
    CROSS JOIN scale AS v
    CROSS JOIN quantiles AS q
)

SELECT
    s.n,
    s.minimum,
    s.maximum,

    o.c::DOUBLE + s.mean_offset
        AS mean_value,

    v.variance_value,
    v.stddev_value,

    CAST(q.q1_100 AS DECIMAL(20, 0)) * 0.01
        AS q1,

    CAST(q.median_100 AS DECIMAL(20, 0)) * 0.01
        AS median_value,

    CAST(q.q3_100 AS DECIMAL(20, 0)) * 0.01
        AS q3,

    CAST(q.p95_100 AS DECIMAL(20, 0)) * 0.01
        AS p95,

    m.skewness,
    m.excess_kurtosis,
    m.lower_outliers,
    m.upper_outliers

FROM statistics AS s

CROSS JOIN origin AS o
CROSS JOIN scale AS v
CROSS JOIN quantiles AS q
CROSS JOIN higher_moments AS m
```

**Process Architectural Summary:**

```mermaid
---
config:
  theme: dark
---
flowchart TD
    subgraph Ordering ["1. Ordering & Indexing"]
        A([Valid integer observations]) -->|ORDER BY val| B[(ranked_values<br/>Zero-based ranks)]
    end

    subgraph QuantilePipeline ["2. Exact Integer Quantile Pipeline"]
        C(quantile_positions<br/>Exact position numerators)
        D(quantile_ranks<br/>Lower & upper ranks via int div)
        E[[quantile_endpoints<br/>Lookup source integer values]]
        F(scaled_quantiles<br/>Exact integer interpolation)
        G[(quantiles<br/>Single pivoted result row)]

        C -->|Numerators| D
        D -->|lo_rank, hi_rank| E
        E -->|lo_val, hi_val| F
        F -->|Scaled Q1–Q4| G
    end

    subgraph MomentsOutliers ["3. Moments & Outlier Classification"]
        H{{higher_moments<br/>Moments & exact integer outlier inequalities}}
        I([Final statistical profile])
        H -->|Moments & flags| I
    end

    %% Cross-stage connections
    B -->|Ranked stream + N| C
    B -->|Lookup table| E
    B -->|Ranked values| H
    G -->|Tukey bounds| H

    %% Dark-mode friendly accent classes
    classDef inputNode fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff
    classDef dataNode fill:#0c4a6e,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef processNode fill:#1e293b,stroke:#94a3b8,stroke-width:1.5px,color:#f8fafc
    classDef verifyNode fill:#451a03,stroke:#fbbf24,stroke-width:2px,color:#fef3c7
    classDef outputNode fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    class A inputNode
    class B,G dataNode
    class C,D,E,F processNode
    class H verifyNode
    class I outputNode

    %% Subtle dark styling for subgraph containers
    style Ordering fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style QuantilePipeline fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style MomentsOutliers fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8

```

The use of `HUGEINT` for the scaled arithmatic was benefitial as it provided a pretty generous intermediate integer range without converting values into floating point representations.

The final multiplication by the exact decimal literal `0.01` produces the fixed point quantiles without the use of ordinary division, which, as stated earlier, ordinary decimal division may cause floating point issues.

#### Exact Outlier Classification

The outlier calculation warranted some extra attention because this was a distinct incident of a false positive as a result of the experiment.

The lower Tukey fence is:
\[
L=Q_1-\frac{3}{2}(Q_3-Q_1)
\]

An observation is classified as a lower outlier when:
\[
x<L
\]

Let:
\[
A=100Q_1,\qquad B=100Q_3
\]

Substituting gives:
\[
x<\frac{A}{100}
-\frac{3(B-A)}{200}
\]

Multiplying both sides by 200 gives:
\[
\boxed{200x<2A-3(B-A)}
\]

Similarly, the upper outlier condition becomes:
\[
\boxed{200x>2B+3(B-A)}
\]

Both comparisons are now entirely integer-based.

Here, the decimal fences do not need to be materlized inside DuckDB to classify the observations correctly. Essentially, the mathematicaly formulation has been changed such that the precision issue is resolved, rather than trying to compensate for it afterwards.

#### Modifications to the Statistical Metadata Model

Modifications to `src/mercatura/profiling/descriptive_schema.py` were as follows:

The following import was added:

```python
from decimal import Decimal, localcontext
```

The `NumericSummary` dataclass was modified such that the original type declarations:

```python
q1: float
median: float
q3: float
p95: float
```

was replaced with:

```python
q1: Decimal = Field(
    max_digits=18,
    decimal_places=2,
)

median: Decimal = Field(
    max_digits=18,
    decimal_places=2,
)

q3: Decimal = Field(
    max_digits=18,
    decimal_places=2,
)

p95: Decimal = Field(
    max_digits=18,
    decimal_places=2,
)
```

The derived IQR and fence dataclass properties were replaced with:

```python
@property
def interquartile_range(self) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40

        return self.q3 - self.q1


@property
def lower_fence(self) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40

        return self.q1 - Decimal("1.5") * self.interquartile_range


@property
def upper_fence(self) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40

        return self.q3 + Decimal("1.5") * self.interquartile_range
```

The explicit use of decimal context prevents the caclulations from depending on low decimal precision.


Within `descriptive.py` the `measure_numeric_distribution()` method was refactored so the quantile and median definitions uses `Decimal` types since DuckDB returns its fixed point decimal results as `Decimal` objects.

Since this update to the implementation represented a behavioural and representational change to the profiling contract, this was versioned:

```python
policy_version: Literal["mercatura-descriptive-v2"] = "mercatura-descriptive-v2"
```

No longer using `mercatura-descriptive-v1`.

The existing regression tests were also updated to use Decimal type assertions to match to `Decimal` object outputs from DuckDB.

Furthermore, addiional regression tests were added:

- A test for exact quantiles at the integer boundaries

- test for detecting outliers under the new definition

- testing a wider distribution numerical domain


#### Results of Checks

An set of experimental checks was run, it was the same set of experimental checks as run before but with the inclusion of genuine outliers, duplicate values, constant populations, and observations that lay exactly on Tukey fences.

The results were as follows:

```bash
========================================================================================================================
MERCATURA — H1C NUMERICAL CORRECTNESS EXPERIMENT
========================================================================================================================
DuckDB version: 2.0.1
Populations: 18
Absolute tolerance: 1E-12
Relative tolerance: 1E-12
Mean tolerance: one ULP or absolute tolerance
Quantile and outlier tolerances: zero

========================================================================================================================
POPULATION: small_values
========================================================================================================================
Input: [0, 1]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                                   0                                    0.0           EXACT
Maximum                                                   1                                    1.0           EXACT
Mean                                                    0.5                                    0.5           EXACT
Variance                                               0.25                                   0.25           EXACT
Std deviation                                           0.5                                    0.5           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                                     0.25                                   0.25           EXACT
Median                                                 0.50                                   0.50           EXACT
Q3                                                     0.75                                   0.75           EXACT
P95                                                    0.95                                   0.95           EXACT
IQR                                                    0.50                                   0.50           EXACT
Lower fence                                          -0.500                                 -0.500           EXACT
Upper fence                                           1.500                                  1.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: N/A
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: medium_offset
========================================================================================================================
Input: [1000000000, 1000000001]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                          1000000000                           1000000000.0           EXACT
Maximum                                          1000000001                           1000000001.0           EXACT
Mean                                           1000000000.5                           1000000000.5           EXACT
Variance                                               0.25                                   0.25           EXACT
Std deviation                                           0.5                                    0.5           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                            1000000000.25                          1000000000.25           EXACT
Median                                        1000000000.50                          1000000000.50           EXACT
Q3                                            1000000000.75                          1000000000.75           EXACT
P95                                           1000000000.95                          1000000000.95           EXACT
IQR                                                    0.50                                   0.50           EXACT
Lower fence                                   999999999.500                          999999999.500           EXACT
Upper fence                                  1000000001.500                         1000000001.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: large_offset
========================================================================================================================
Input: [1000000000000000, 1000000000000001]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    1000000000000000                     1000000000000000.0           EXACT
Maximum                                    1000000000000001                     1000000000000001.0           EXACT
Mean                                     1000000000000000.5                     1000000000000000.5           EXACT
Variance                                               0.25                                   0.25           EXACT
Std deviation                                           0.5                                    0.5           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                      1000000000000000.25                    1000000000000000.25           EXACT
Median                                  1000000000000000.50                    1000000000000000.50           EXACT
Q3                                      1000000000000000.75                    1000000000000000.75           EXACT
P95                                     1000000000000000.95                    1000000000000000.95           EXACT
IQR                                                    0.50                                   0.50           EXACT
Lower fence                             999999999999999.500                    999999999999999.500           EXACT
Upper fence                            1000000000000001.500                   1000000000000001.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: safe_integer_boundary
========================================================================================================================
Input: [9007199254740990, 9007199254740991]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    9007199254740990                     9007199254740990.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                     9007199254740990.5                     9007199254740990.0      WITHIN TOL
Variance                                               0.25                                   0.25           EXACT
Std deviation                                           0.5                                    0.5           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                      9007199254740990.25                    9007199254740990.25           EXACT
Median                                  9007199254740990.50                    9007199254740990.50           EXACT
Q3                                      9007199254740990.75                    9007199254740990.75           EXACT
P95                                     9007199254740990.95                    9007199254740990.95           EXACT
IQR                                                    0.50                                   0.50           EXACT
Lower fence                            9007199254740989.500                   9007199254740989.500           EXACT
Upper fence                            9007199254740991.500                   9007199254740991.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 5.00000000E-1           Relative: 5.55111512E-15%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: reversed_boundary
========================================================================================================================
Input: [9007199254740991, 9007199254740990]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    9007199254740990                     9007199254740990.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                     9007199254740990.5                     9007199254740990.0      WITHIN TOL
Variance                                               0.25                                   0.25           EXACT
Std deviation                                           0.5                                    0.5           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                      9007199254740990.25                    9007199254740990.25           EXACT
Median                                  9007199254740990.50                    9007199254740990.50           EXACT
Q3                                      9007199254740990.75                    9007199254740990.75           EXACT
P95                                     9007199254740990.95                    9007199254740990.95           EXACT
IQR                                                    0.50                                   0.50           EXACT
Lower fence                            9007199254740989.500                   9007199254740989.500           EXACT
Upper fence                            9007199254740991.500                   9007199254740991.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 5.00000000E-1           Relative: 5.55111512E-15%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: negative_boundary
========================================================================================================================
Input: [-9007199254740991, -9007199254740990]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                   -9007199254740991                    -9007199254740991.0           EXACT
Maximum                                   -9007199254740990                    -9007199254740990.0           EXACT
Mean                                    -9007199254740990.5                    -9007199254740990.0      WITHIN TOL
Variance                                               0.25                                   0.25           EXACT
Std deviation                                           0.5                                    0.5           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                     -9007199254740990.75                   -9007199254740990.75           EXACT
Median                                 -9007199254740990.50                   -9007199254740990.50           EXACT
Q3                                     -9007199254740990.25                   -9007199254740990.25           EXACT
P95                                    -9007199254740990.05                   -9007199254740990.05           EXACT
IQR                                                    0.50                                   0.50           EXACT
Lower fence                           -9007199254740991.500                  -9007199254740991.500           EXACT
Upper fence                           -9007199254740989.500                  -9007199254740989.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 5.00000000E-1           Relative: 5.55111512E-15%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: wide_integer_domain
========================================================================================================================
Input: [-9007199254740991, 9007199254740991]
Population size: 2
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                   -9007199254740991                    -9007199254740991.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                                      0                                    0.0           EXACT
Variance                   81129638414606663681390495662081                  8.112963841460666e+31      WITHIN TOL
Std deviation                              9007199254740991                     9007199254740991.0           EXACT
Skewness                                                  0                                    0.0           EXACT
Excess kurtosis                                          -2                                   -2.0           EXACT
Q1                                     -4503599627370495.50                   -4503599627370495.50           EXACT
Median                                                 0.00                                   0.00           EXACT
Q3                                      4503599627370495.50                    4503599627370495.50           EXACT
P95                                     8106479329266891.90                    8106479329266891.90           EXACT
IQR                                     9007199254740991.00                    9007199254740991.00           EXACT
Lower fence                          -18014398509481982.000                 -18014398509481982.000           EXACT
Upper fence                           18014398509481982.000                  18014398509481982.000           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: N/A
Variance            Absolute: 1.00000000E+0           Relative: 1.23259516E-30%
Std deviation       Absolute: 0                       Relative: 0.00000000E+8%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 0                       Relative: 0.00000000E+8%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: N/A
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: genuine_upper_outlier
========================================================================================================================
Input: [0, 1, 1, 2, 10]
Population size: 5
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                                   0                                    0.0           EXACT
Maximum                                                  10                                   10.0           EXACT
Mean                                                    2.8                                    2.8      WITHIN TOL
Variance                                              13.36                                  13.36      WITHIN TOL
Std deviation                3.6551333764994130512066144E+0                      3.655133376499413      WITHIN TOL
Skewness                     1.3889087438578841052085803E+0                      1.388908743857884      WITHIN TOL
Excess kurtosis              1.0410914697551005772885367E-1                    0.10410914697550933      WITHIN TOL
Q1                                                     1.00                                   1.00           EXACT
Median                                                 1.00                                   1.00           EXACT
Q3                                                     2.00                                   2.00           EXACT
P95                                                    8.40                                   8.40           EXACT
IQR                                                    1.00                                   1.00           EXACT
Lower fence                                          -0.500                                 -0.500           EXACT
Upper fence                                           3.500                                  3.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            1                                      1           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: N/A
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 1.77635684E-16          Relative: 6.34413157E-15%
Variance            Absolute: 5.68434189E-16          Relative: 4.25474692E-15%
Std deviation       Absolute: 1.15775707E-16          Relative: 3.16748243E-15%
Skewness            Absolute: 1.17948087E-16          Relative: 8.49214088E-15%
Excess kurtosis     Absolute: 7.32001182E-16          Relative: 7.03109384E-13%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: 0.00000000E+8%

========================================================================================================================
POPULATION: translated_upper_outlier
========================================================================================================================
Input: [9007199254740981, 9007199254740982, 9007199254740982, 9007199254740983, 9007199254740991]
Population size: 5
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    9007199254740981                     9007199254740981.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                     9007199254740983.8                     9007199254740984.0      WITHIN TOL
Variance                                              13.36                                  13.36      WITHIN TOL
Std deviation                3.6551333764994130512066144E+0                      3.655133376499413      WITHIN TOL
Skewness                     1.3889087438578841052085803E+0                      1.388908743857884      WITHIN TOL
Excess kurtosis              1.0410914697551005772885367E-1                    0.10410914697550933      WITHIN TOL
Q1                                      9007199254740982.00                    9007199254740982.00           EXACT
Median                                  9007199254740982.00                    9007199254740982.00           EXACT
Q3                                      9007199254740983.00                    9007199254740983.00           EXACT
P95                                     9007199254740989.40                    9007199254740989.40           EXACT
IQR                                                    1.00                                   1.00           EXACT
Lower fence                            9007199254740980.500                   9007199254740980.500           EXACT
Upper fence                            9007199254740984.500                   9007199254740984.500           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            1                                      1           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 2.00000000E-1           Relative: 2.22044605E-15%
Variance            Absolute: 5.68434189E-16          Relative: 4.25474692E-15%
Std deviation       Absolute: 1.15775707E-16          Relative: 3.16748243E-15%
Skewness            Absolute: 1.17948087E-16          Relative: 8.49214088E-15%
Excess kurtosis     Absolute: 7.32001182E-16          Relative: 7.03109384E-13%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: 0.00000000E+8%

========================================================================================================================
POPULATION: genuine_lower_outlier
========================================================================================================================
Input: [-10, -2, -1, -1, 0]
Population size: 5
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                                 -10                                  -10.0           EXACT
Maximum                                                   0                                    0.0           EXACT
Mean                                                   -2.8                                   -2.8      WITHIN TOL
Variance                                              13.36                                  13.36      WITHIN TOL
Std deviation                3.6551333764994130512066144E+0                      3.655133376499413      WITHIN TOL
Skewness                    -1.3889087438578841052085803E+0                     -1.388908743857884      WITHIN TOL
Excess kurtosis              1.0410914697551005772885367E-1                    0.10410914697550933      WITHIN TOL
Q1                                                    -2.00                                  -2.00           EXACT
Median                                                -1.00                                  -1.00           EXACT
Q3                                                    -1.00                                  -1.00           EXACT
P95                                                   -0.20                                  -0.20           EXACT
IQR                                                    1.00                                   1.00           EXACT
Lower fence                                          -3.500                                 -3.500           EXACT
Upper fence                                           0.500                                  0.500           EXACT
Lower outliers                                            1                                      1           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: N/A
Mean                Absolute: 1.77635684E-16          Relative: 6.34413157E-15%
Variance            Absolute: 5.68434189E-16          Relative: 4.25474692E-15%
Std deviation       Absolute: 1.15775707E-16          Relative: 3.16748243E-15%
Skewness            Absolute: 1.17948087E-16          Relative: 8.49214088E-15%
Excess kurtosis     Absolute: 7.32001182E-16          Relative: 7.03109384E-13%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: 0.00000000E+8%
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: translated_lower_outlier
========================================================================================================================
Input: [-9007199254740991, -9007199254740983, -9007199254740982, -9007199254740982, -9007199254740981]
Population size: 5
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                   -9007199254740991                    -9007199254740991.0           EXACT
Maximum                                   -9007199254740981                    -9007199254740981.0           EXACT
Mean                                    -9007199254740983.8                    -9007199254740984.0      WITHIN TOL
Variance                                              13.36                                  13.36      WITHIN TOL
Std deviation                3.6551333764994130512066144E+0                      3.655133376499413      WITHIN TOL
Skewness                    -1.3889087438578841052085803E+0                     -1.388908743857884      WITHIN TOL
Excess kurtosis              1.0410914697551005772885367E-1                    0.10410914697550933      WITHIN TOL
Q1                                     -9007199254740983.00                   -9007199254740983.00           EXACT
Median                                 -9007199254740982.00                   -9007199254740982.00           EXACT
Q3                                     -9007199254740982.00                   -9007199254740982.00           EXACT
P95                                    -9007199254740981.20                   -9007199254740981.20           EXACT
IQR                                                    1.00                                   1.00           EXACT
Lower fence                           -9007199254740984.500                  -9007199254740984.500           EXACT
Upper fence                           -9007199254740980.500                  -9007199254740980.500           EXACT
Lower outliers                                            1                                      1           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 2.00000000E-1           Relative: 2.22044605E-15%
Variance            Absolute: 5.68434189E-16          Relative: 4.25474692E-15%
Std deviation       Absolute: 1.15775707E-16          Relative: 3.16748243E-15%
Skewness            Absolute: 1.17948087E-16          Relative: 8.49214088E-15%
Excess kurtosis     Absolute: 7.32001182E-16          Relative: 7.03109384E-13%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: 0.00000000E+8%
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: exclusive_outlier_fences
========================================================================================================================
Input: [-3, 0, 0, 1, 2, 2, 5]
Population size: 7
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                                  -3                                   -3.0           EXACT
Maximum                                                   5                                    5.0           EXACT
Mean                                                      1                                    1.0           EXACT
Variance                     5.1428571428571428571428571E+0                      5.142857142857143      WITHIN TOL
Std deviation                2.2677868380553633632870992E+0                     2.2677868380553634      WITHIN TOL
Skewness                                              0E-99                                    0.0           EXACT
Excess kurtosis             -2.1296296296296296296296296E-1                    -0.2129629629629628      WITHIN TOL
Q1                                                     0.00                                   0.00           EXACT
Median                                                 1.00                                   1.00           EXACT
Q3                                                     2.00                                   2.00           EXACT
P95                                                    4.10                                   4.10           EXACT
IQR                                                    2.00                                   2.00           EXACT
Lower fence                                          -3.000                                 -3.000           EXACT
Upper fence                                           5.000                                  5.000           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 3.80647894E-16          Relative: 7.40148683E-15%
Std deviation       Absolute: 4.42753822E-17          Relative: 1.95236084E-15%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 1.64477485E-16          Relative: 7.72329061E-14%
Q1                  Absolute: 0                       Relative: N/A
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: translated_exclusive_fences
========================================================================================================================
Input: [9007199254740983, 9007199254740986, 9007199254740986, 9007199254740987, 9007199254740988, 9007199254740988, 9007199254740991]
Population size: 7
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    9007199254740983                     9007199254740983.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                       9007199254740987                     9007199254740987.0           EXACT
Variance                     5.1428571428571428571428571E+0                      5.142857142857143      WITHIN TOL
Std deviation                2.2677868380553633632870992E+0                     2.2677868380553634      WITHIN TOL
Skewness                                              0E-99                                    0.0           EXACT
Excess kurtosis             -2.1296296296296296296296296E-1                    -0.2129629629629628      WITHIN TOL
Q1                                      9007199254740986.00                    9007199254740986.00           EXACT
Median                                  9007199254740987.00                    9007199254740987.00           EXACT
Q3                                      9007199254740988.00                    9007199254740988.00           EXACT
P95                                     9007199254740990.10                    9007199254740990.10           EXACT
IQR                                                    2.00                                   2.00           EXACT
Lower fence                            9007199254740983.000                   9007199254740983.000           EXACT
Upper fence                            9007199254740991.000                   9007199254740991.000           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 3.80647894E-16          Relative: 7.40148683E-15%
Std deviation       Absolute: 4.42753822E-17          Relative: 1.95236084E-15%
Skewness            Absolute: 0                       Relative: N/A
Excess kurtosis     Absolute: 1.64477485E-16          Relative: 7.72329061E-14%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: constant_population
========================================================================================================================
Input: [9007199254740991, 9007199254740991, 9007199254740991]
Population size: 3
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    9007199254740991                     9007199254740991.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                       9007199254740991                     9007199254740991.0           EXACT
Variance                                                  0                                    0.0           EXACT
Std deviation                                             0                                    0.0           EXACT
Skewness                                               None                                   None            PASS
Excess kurtosis                                        None                                   None            PASS
Q1                                      9007199254740991.00                    9007199254740991.00           EXACT
Median                                  9007199254740991.00                    9007199254740991.00           EXACT
Q3                                      9007199254740991.00                    9007199254740991.00           EXACT
P95                                     9007199254740991.00                    9007199254740991.00           EXACT
IQR                                                    0.00                                   0.00           EXACT
Lower fence                            9007199254740991.000                   9007199254740991.000           EXACT
Upper fence                            9007199254740991.000                   9007199254740991.000           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 0                       Relative: N/A
Std deviation       Absolute: 0                       Relative: N/A
Skewness             Undefined
Excess kurtosis      Undefined
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: N/A
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: singleton_population
========================================================================================================================
Input: [9007199254740991]
Population size: 1
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                    9007199254740991                     9007199254740991.0           EXACT
Maximum                                    9007199254740991                     9007199254740991.0           EXACT
Mean                                       9007199254740991                     9007199254740991.0           EXACT
Variance                                                  0                                    0.0           EXACT
Std deviation                                             0                                    0.0           EXACT
Skewness                                               None                                   None            PASS
Excess kurtosis                                        None                                   None            PASS
Q1                                      9007199254740991.00                    9007199254740991.00           EXACT
Median                                  9007199254740991.00                    9007199254740991.00           EXACT
Q3                                      9007199254740991.00                    9007199254740991.00           EXACT
P95                                     9007199254740991.00                    9007199254740991.00           EXACT
IQR                                                    0.00                                   0.00           EXACT
Lower fence                            9007199254740991.000                   9007199254740991.000           EXACT
Upper fence                            9007199254740991.000                   9007199254740991.000           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            0                                      0           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 0                       Relative: N/A
Std deviation       Absolute: 0                       Relative: N/A
Skewness             Undefined
Excess kurtosis      Undefined
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: N/A
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: N/A

========================================================================================================================
POPULATION: zero_iqr_with_outliers
========================================================================================================================
Input: [1, 1, 1, 1, 1, 10]
Population size: 6
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                                   1                                    1.0           EXACT
Maximum                                                  10                                   10.0           EXACT
Mean                                                    2.5                                    2.5           EXACT
Variance                                              11.25                                  11.25           EXACT
Std deviation                3.3541019662496845446137605E+0                     3.3541019662496847      WITHIN TOL
Skewness                     1.7888543819998317571273389E+0                     1.7888543819998322      WITHIN TOL
Excess kurtosis              1.2000000000000000000000000E+0                     1.2000000000000002      WITHIN TOL
Q1                                                     1.00                                   1.00           EXACT
Median                                                 1.00                                   1.00           EXACT
Q3                                                     1.00                                   1.00           EXACT
P95                                                    7.75                                   7.75           EXACT
IQR                                                    0.00                                   0.00           EXACT
Lower fence                                           1.000                                  1.000           EXACT
Upper fence                                           1.000                                  1.000           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            1                                      1           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 0                       Relative: 0.00000000E+8%
Variance            Absolute: 0                       Relative: 0.00000000E+8%
Std deviation       Absolute: 1.62963456E-16          Relative: 4.85863154E-15%
Skewness            Absolute: 3.97776290E-16          Relative: 2.22363706E-14%
Excess kurtosis     Absolute: 1.77635684E-16          Relative: 1.48029737E-14%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: N/A
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: 0.00000000E+8%

========================================================================================================================
POPULATION: asymmetric_distribution
========================================================================================================================
Input: [1, 1, 1, 2, 3, 8, 15]
Population size: 7
Population reconciliation: PASS
Serialisation round trip: PASS
SQL Decimal representation: PASS
Model Decimal representation: PASS
JSON Decimal preservation: PASS

Statistic                                         Reference                         Profile result          Status
------------------------------------------------------------------------------------------------------------------------
Minimum                                                   1                                    1.0           EXACT
Maximum                                                  15                                   15.0           EXACT
Mean                         4.4285714285714285714285714E+0                      4.428571428571429      WITHIN TOL
Variance                     2.3959183673469387755102041E+1                      23.95918367346939      WITHIN TOL
Std deviation                4.8948119140033754472779145E+0                      4.894811914003376      WITHIN TOL
Skewness                     1.3263207344910283630000080E+0                     1.3263207344910282      WITHIN TOL
Excess kurtosis              2.6142949597903467810511102E-1                    0.26142949597903353      WITHIN TOL
Q1                                                     1.00                                   1.00           EXACT
Median                                                 2.00                                   2.00           EXACT
Q3                                                     5.50                                   5.50           EXACT
P95                                                   12.90                                  12.90           EXACT
IQR                                                    4.50                                   4.50           EXACT
Lower fence                                          -5.750                                 -5.750           EXACT
Upper fence                                          12.250                                 12.250           EXACT
Lower outliers                                            0                                      0           EXACT
Upper outliers                                            1                                      1           EXACT

NUMERICAL ERROR
------------------------------------------------------------------------------------------------------------------------
Minimum             Absolute: 0                       Relative: 0.00000000E+8%
Maximum             Absolute: 0                       Relative: 0.00000000E+8%
Mean                Absolute: 2.53765263E-16          Relative: 5.73018335E-15%
Variance            Absolute: 2.17513082E-15          Relative: 9.07848470E-15%
Std deviation       Absolute: 4.49419975E-16          Relative: 9.18155759E-15%
Skewness            Absolute: 1.99240456E-16          Relative: 1.50220419E-14%
Excess kurtosis     Absolute: 1.14545628E-15          Relative: 4.38151127E-13%
Q1                  Absolute: 0                       Relative: 0.00000000E+8%
Median              Absolute: 0                       Relative: 0.00000000E+8%
Q3                  Absolute: 0                       Relative: 0.00000000E+8%
P95                 Absolute: 0                       Relative: 0.00000000E+8%
IQR                 Absolute: 0                       Relative: 0.00000000E+8%
Lower fence         Absolute: 0                       Relative: 0.00000000E+8%
Upper fence         Absolute: 0                       Relative: 0.00000000E+8%
Lower outliers      Absolute: 0                       Relative: N/A
Upper outliers      Absolute: 0                       Relative: 0.00000000E+8%

========================================================================================================================
POPULATION: empty_population
========================================================================================================================
Input: []
Population size: 0
Population reconciliation: PASS
Serialisation round trip: PASS
Empty population behaviour: PASS

========================================================================================================================
EXPERIMENT SUMMARY
========================================================================================================================
small_values                                 PASS
medium_offset                                PASS
large_offset                                 PASS
safe_integer_boundary                        PASS
reversed_boundary                            PASS
negative_boundary                            PASS
wide_integer_domain                          PASS
genuine_upper_outlier                        PASS
translated_upper_outlier                     PASS
genuine_lower_outlier                        PASS
translated_lower_outlier                     PASS
exclusive_outlier_fences                     PASS
translated_exclusive_fences                  PASS
constant_population                          PASS
singleton_population                         PASS
zero_iqr_with_outliers                       PASS
asymmetric_distribution                      PASS
empty_population                             PASS
------------------------------------------------------------------------------------------------------------------------
Populations tested: 18
Populations passed: 18
Total checks:       360
Checks passed:      360
Checks failed:      0

ALL EXPERIMENTAL CHECKS PASSED
========================================================================================================================

```

All the check passed. Verfying the successful implementation of the exact quantile logic, and marked a notable improvement to the original profiling engine.

#### Positive Integer Boundary

This was previously our most problematic population.

| **Statistic** | **Original** | **Centred moments** | **Final implementation** |
| :--- | :---: | :---: | :---: |
| Variance ($\sigma^2$) | $0.50$ | $0.25$ | $0.25$ |
| Standard deviation ($\sigma$) | $0.7071$ | $0.50$ | $0.50$ |
| Skewness ($\gamma_1$) | $1.4142$ | $0$ | $0$ |
| Excess kurtosis ($\gamma_2$) | $-1$ | $-2$ | $-2$ |
| Interquartile range ($\text{IQR}$) | $0$ | $0$ | $0.50$ |
| False upper outliers ($C_{\text{high}}$) | $1$ | $1$ | $0$ |

---

#### Numerical Error Eliminated

Absolute percentage error ($\text{APE} = \left\lvert \frac{\hat{\theta} - \theta}{\theta} \right\rvert \times 100\%$) relative to the mathematical reference:

| **Statistic** | **Original** | **Centred** | **Exact quantiles** |
| :--- | :---: | :---: | :---: |
| Variance ($\sigma^2$) | $100\%$ | $0\%$ | $0\%$ |
| Interquartile range ($\text{IQR}$) | $100\%$ | $100\%$ | $0\%$ |
| Standard deviation ($\sigma$) | $41.42\%$ | $0\%$ | $0\%$ |
| Excess kurtosis ($\gamma_2$) | $50\%$ | $0\%$ | $0\%$ |


The final results demonstrated zero quantile, IQR, Tukey fence, and outlier count error at both the positive and negative integer boundaries.


#### Genuine Outliers Remain Detectable

This was quite significant. We have not simply eliminated false positives by suppressing all outliers.

| **Population** | **Lower outliers ($C_{\text{low}}$)** | **Upper outliers ($C_{\text{high}}$)** | **Result** |
| :--- | :---: | :---: | :---: |
| Genuine upper outlier | $0$ | $1$ | Correct |
| Translated upper outlier | $0$ | $1$ | Correct |
| Genuine lower outlier | $1$ | $0$ | Correct |
| Translated lower outlier | $1$ | $0$ | Correct |
| Exclusive fences | $0$ | $0$ | Correct |
| Translated exclusive fences | $0$ | $0$ | Correct |
| Zero IQR population | $0$ | $1$ | Correct |
| Asymmetric population | $0$ | $1$ | Correct |

The translated populations ($X' = \{x_i + c : x_i \in X\}$) preserve the distribution shape and outlier classification, even when shifted close to the maximum supported integer magnitude ($x_{\max}$).


#### Zero IQR Remains a Legitimate Statistical Result

Your experiment with the population $X = [1, 1, 1, 1, 1, 10]$ ($N = 6$) correctly returns an $\text{IQR}$ of $0$ and $1$ upper outlier.

| **Metric** | **Mathematical Derivation** | **Result** |
| :--- | :--- | :---: |
| Quartiles | $Q_1 = 1, \quad \text{Median} = 1, \quad Q_3 = 1$ | $1$ |
| Interquartile range | $\text{IQR} = Q_3 - Q_1 = 1 - 1$ | $0$ |
| Lower Tukey fence | $L = Q_1 - 1.5 \cdot \text{IQR} = 1 - 1.5(0)$ | $1$ |
| Upper Tukey fence | $U = Q_3 + 1.5 \cdot \text{IQR} = 1 + 1.5(0)$ | $1$ |
| Lower outlier count | $C_{\text{low}} = \sum_{i=1}^{N} \mathbb{I}(x_i < 1)$ | $0$ |
| Upper outlier count | $C_{\text{high}} = \sum_{i=1}^{N} \mathbb{I}(x_i > 1)$ | $1$ (at $x_6 = 10$) |

> **Zero-IQR Population:** One observation ($x_6 = 10$) lies strictly above the upper fence ($x_i > U$). This is a statistical finding, not necessarily a business data defect.

This reinforces an important distinction from the earlier descriptive profiling experiments: $\text{IQR} = 0$ is not inherently erroneous. It becomes erroneous only when finite numerical precision causes a genuinely nonzero interquartile range ($\text{IQR} > 0$) to collapse to zero ($\widehat{\text{IQR}} = 0$).

#### What Numerical Guarantees Have Now Been Established?

| **Metric** | **Numerical guarantee** | **Mathematical Guarantee / Domain** |
| :--- | :--- | :--- |
| Population counts | Exact integer arithmetic | $N, D, S, F \in \mathbb{Z}_{\ge 0}$ with zero rounding error |
| Minimum and maximum | Exact within the supported input domain | $\min(X), \max(X) \in [x_{\min}, x_{\max}] \subset \mathbb{Z}$ |
| Q1, median, Q3, P95 | Exact fixed-point interpolation | $Q_p = (1 - \alpha)x_{(k)} + \alpha x_{(k+1)} \in \mathbb{D}_2$ for $p \in \{0.25, 0.50, 0.75, 0.95\}$ |
| IQR and Tukey fences | Exact decimal arithmetic | $\text{IQR} = Q_3 - Q_1 \in \mathbb{D}_2; \quad L, U = Q_{1,3} \mp 1.5 \cdot \text{IQR} \in \mathbb{D}_3$ |
| Outlier counts | Exact integer comparisons | $C_{\text{low}} = \sum \mathbb{I}(x_i < L), \quad C_{\text{high}} = \sum \mathbb{I}(x_i > U) \in \mathbb{Z}_{\ge 0}$ |
| Mean | Approximate binary64 | $\hat{\mu} = \operatorname{fl}_{64}(x_0 + \mu_y) \in \mathbb{F}_{64}$ (subject to final `float64` representation rounding) |
| Variance and standard deviation | Stabilised binary64 | $\hat{\sigma}^2 = \operatorname{fl}_{64}\!\left(\frac{1}{N}\sum (y_i - \mu_y)^2\right), \quad \hat{\sigma} = \sqrt{\hat{\sigma}^2} \in \mathbb{F}_{64}$ |
| Skewness and excess kurtosis | Stabilised binary64 | $\hat{\gamma}_1 = \frac{1}{N}\sum \left(\frac{y_i - \mu_y}{\sigma}\right)^3, \quad \hat{\gamma}_2 = \frac{1}{N}\sum \left(\frac{y_i - \mu_y}{\sigma}\right)^4 - 3 \in \mathbb{F}_{64}$ |
| Quantile JSON representation | Lossless decimal strings | Serialised as exact base-10 string literals (preventing IEEE-754 parser truncation) |

The exact quantile guarantee follows mathematically from the fixed integer domain ($\mathbb{Z}$) and selected probabilities ($p \in \{0.25, 0.50, 0.75, 0.95\}$, which yield exact two-decimal-place weights). The approximate moment accuracy is supported by the conducted experiments, but is not a universal floating point error bound.

---



### Incomplete Numerical Summary Validation

The existing `NumericSummary` model was deemed incomplete. The model checks quantile ordering, non-negative variance, finite values, and the availiability of standardised moments. However, it did not enfore a wealth of other important mathematical relationships.

For example, missing relationships include:


| **Missing invariant** | **Mathematical requirement** |
| :--- | :--- |
| Mean bounds | $\min(X) \leq \mu \leq \max(X)$ |
| Variance consistency | $\sigma^2 = \operatorname{Var}(X)$ |
| Constant population | $\sigma^2 = 0 \implies D = 1$ (or $\forall x_i, x_j \in X, \; x_i = x_j$) |
| Kurtosis lower bound | $\gamma_2 \geq -2$ (for $\sigma^2 > 0$) |
| Pearson's inequality | $\gamma_2 \geq \gamma_1^2 - 2$ |


With the execution engine producing substantially more relaible statistical evidence, one issue was solved. But the metadata models were also enriched such that impossible statistical claims are rejected. The above invariants in the table further solidify the quality of the source discovery engine.

Further delving into these invarients:

#### Invariant 1 — Mean bounds

The arithmetic mean must lie within the population's minimum and maximum:
\[
x_{\min}\leq\mu\leq x_{\max}
\]

For example, this is impossible:

- minimum = 1
- maximum = 4
- mean = 100

#### Invariant 2 — Variance and standard deviation consistency

By definition:
\[
\sigma=\sqrt{\operatorname{Var}(X)}
\]

Because both values use floating point representations, compare them using a numerical tolerance rather than require bit-for-bit equality.


#### Invariant 3 — Constant populations

For a nonempty population:
\[
\sigma^2=0
\iff
x_{\min}=x_{\max}
\]

When this condition holds, the mean and every quantile must equal that constant value, and no Tukey outliers can exist.


#### Invariant 4 — Pearson's moment inequality

For population skewness \(\gamma_1\) and population excess kurtosis \(\gamma_2\):
\[
\boxed{\gamma_2\geq\gamma_1^2-2}
\]

This also establishes the familiar lower bound:
\[
\gamma_2\geq-2
\]

The inequality follows from the relationship between standardised third and fourth central moments.


#### Invariant 5 — Singleton population consistency
If a numerical population contains exactly one observation, its minimum and maximum must be identical.


---


#### Implementation

The existing `NumericSummary.validate_summary()` method was updated with the following:

```python
@model_validator(mode="after")
def validate_summary(self) -> Self:
    # Exact ordering of location statistics.
    if not (self.minimum <= self.q1 <= self.median <= self.q3 <= self.p95 <= self.maximum):
        raise ValueError("invalid quantile ordering")

    # The arithmetic mean must lie within the support.
    if not self.minimum <= self.mean <= self.maximum:
        raise ValueError("mean outside population bounds")

    # Standardised moments are undefined for zero variance.
    if self.stddev_pop == 0:
        if self.skewness_pop is not None or self.excess_kurtosis_pop is not None:
            raise ValueError("standardized moments undefined for zero variance")

    elif self.skewness_pop is None or self.excess_kurtosis_pop is None:
        raise ValueError("non-constant population requires standardized moments")

    # Variance and standard deviation must agree.
    if not isclose(
        self.stddev_pop,
        sqrt(self.variance_pop),
        rel_tol=1e-12,
        abs_tol=0.0,
    ):
        raise ValueError("variance and standard deviation are inconsistent")

    # Constant populations have zero variance, and vice versa.
    is_constant = self.minimum == self.maximum
    has_zero_variance = self.variance_pop == 0

    if is_constant != has_zero_variance:
        raise ValueError("population range and variance are inconsistent")

    # Constant populations cannot contain Tukey outliers.
    if is_constant and self.outlier_count != 0:
        raise ValueError("constant population cannot contain outliers")

    # Pearson's inequality for population moments.
    if self.skewness_pop is not None and self.excess_kurtosis_pop is not None:
        minimum_kurtosis = self.skewness_pop * self.skewness_pop - 2.0

        if self.excess_kurtosis_pop < minimum_kurtosis and not isclose(
            self.excess_kurtosis_pop,
            minimum_kurtosis,
            rel_tol=1e-12,
            abs_tol=1e-12,
        ):
            raise ValueError("population moments violate Pearson's inequality")

    return self
```

`NumericProfile` was strengthened with the following update to the `validate_population()` method:

```python
@model_validator(mode="after")
def validate_population(self) -> Self:
    if self.count == 0:
        if self.summary is not None:
            raise ValueError("empty numerical population has a summary")

        return self

    if self.summary is None:
        raise ValueError("non-empty numerical population lacks a summary")

    if self.summary.outlier_count > self.count:
        raise ValueError("outlier count exceeds population")

    if self.count == 1 and self.summary.minimum != self.summary.maximum:
        raise ValueError("singleton population has inconsistent bounds")

    return self
```

An expansion of the testing suite was conducted to accomodate the updates.

Additional tests includes cases with impossible means, inconsistent dispersion measurements and invalid central moments.

All tests passed in this increment.

---
