# Startistical Correctness and Numerical Stability Guide

## Purpose

The descriptive data profiler converts the source data observations into statistical evidence for the future data contracts, quality checks, and semantic mappings. The computed statistics were done in such a war to preserve representation, have the required precision, and the metadata model rejects all instances of impossible statistical combinations or measurements.

This is a more brief guide to the fixes conducted for the source profiler, see `docs/hardening` for more detailed accounts of the full hardening implementation.

---

```mermaid
---
config:
  theme: dark
---
flowchart TD
    subgraph Ingestion ["1. Input & Engine"]
        A([Source integers]) -->|Columnar scan| B[[DuckDB profiling]]
    end

    subgraph Profiling ["2. Parallel Statistical Tracks"]
        direction TB
        subgraph ApproxTrack ["Floating-Point Track"]
            C(Approximate central moments)
        end
        subgraph ExactTrack ["Integer Arithmetic Track"]
            D(Exact order statistics and fences)
        end
    end

    subgraph Serialization ["3. Validation & Serialization"]
        E{{Validated Pydantic evidence}}
        F([Versioned JSON representation])
        E -->|Schema-verified payload| F
    end

    %% Cross-stage connections
    B -->|IEEE 754 float64| C
    B -->|Lossless integer math| D
    C -->|Skewness & kurtosis| E
    D -->|Quantiles & outlier flags| E

    %% Dark-mode friendly accent classes
    classDef inputNode fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff
    classDef processNode fill:#1e293b,stroke:#94a3b8,stroke-width:1.5px,color:#f8fafc
    classDef verifyNode fill:#451a03,stroke:#fbbf24,stroke-width:2px,color:#fef3c7
    classDef outputNode fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    class A inputNode
    class B,C,D processNode
    class E verifyNode
    class F outputNode

    %% Subtle dark styling for subgraph containers
    style Ingestion fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Profiling fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style ApproxTrack fill:#111827,stroke:#1e293b,color:#cbd5e1
    style ExactTrack fill:#111827,stroke:#1e293b,color:#cbd5e1
    style Serialization fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8

```

### Frequency Distrubition Validation

Let $N$ be the non-null population size, $D$ the number of distinct values, $S$ the number of singleton values and $F$ the maximum frequency. The original model checked bounds such as $FD\geq N$, but these did not account for the interaction between singleton counts and repeated values.

For example, $N=4$, $D=2$, $S=2$, $F=2$ was accepted by the original count constraints despite being impossible: two singleton values account for exactly two observations.

Partition the population into singleton and repeated values. Let $R=D-S$ and $M=N-S$.

If $R=0$, all values occur once, so $N=D=S$ and $F=1$. Otherwise, at least one repeated value must occur $F$ times, every other repeated value must occur at least twice, and no repeated value can occur more than $F$ times. Thus:
\[
F\geq 2,\qquad F+2(R-1)\leq M\leq RF.
\]
After the basic integer bounds have been checked, these constraints establish feasibility of the four counts. They do not prove that the entropy and concentration describe the same frequency distribution. The model therefore retains its theoretical entropy and HHI bounds as separate checks.

The extra validation is constant-time and does not require storing the underlying frequency table. This is the essential distinction between validating a compact statistical representation and recomputing its evidence.

---

### IEEE 754 and Failure of Naive Statistical Arithmetic

Binary64 has 53 bits of significand precision. All integers in the profiler's supported interval $-(2^{53}-1),2^{53}-1$ are exactly representable, but arbitrary fractional results derived from them are not. Within a normal binary exponent interval, floating-point spacing is:
\[
\operatorname{ULP}(x)=2^{\lfloor\log_2 |x|\rfloor-52}.
\]
At $a=2^{53}-2$, the spacing is one. The exact mean of $a,a+1$ is $a+0.5$, which cannot be represented in binary64. Its exact variance is $0.25$, standard deviation $0.5$, skewness $0$ and excess kurtosis $-2$.

An experiment showed that the original numerical query returned variance 0.5 in forward order and 0.0 in reversed order. This exposed a failure of translation and permutation invariance, rather than just a display rounding issue. The observed behaviour is consistent with rounding in an online variance algorithm known as Welford's algorithm for variance, which is what DuckDB uses.

### Centred two-pass moments

Instead of computing central moments directly on large absolute values, choose an integer midpoint origin $c$ and calculate $y_i=x_i-c$ before casting to DOUBLE. The SQL uses integer division towards zero; either neighbouring integer midpoint is suitable for an odd negative sum.
\[
\mu_y=\frac{1}{N}\sum_i y_i,\qquad
\sigma^2=\frac{1}{N}\sum_i(y_i-\mu_y)^2.
\]
\[
\gamma_1=\frac{1}{N}\sum_i\left(\frac{y_i-\mu_y}{\sigma}\right)^3,
\qquad
\gamma_2=\frac{1}{N}\sum_i\left(\frac{y_i-\mu_y}{\sigma}\right)^4-3.
\]

**Representative SQL:**

```sql
(integer_value - c)::DOUBLE AS y
FAVG(POWER(y - mean_offset, 2)) AS variance_value
```

Translation preserves variance and standardised central moments. DuckDB's compensated averaging and the centred two-pass calculation substantially improve stability for narrow, large offset populations. Absolute mean reconstruction can still round; arbitrary mixed sign distributions may still suffer cancellation. These are approximate floating point statistics, not an exact or universally bounded implementation.

### Exact quantiles and outlier classification

Another experiment showed that stabilising moments alone did not solve the problem. At the positive boundary the floating point IQR collapsed from its correct value of 0.5 to zero, producing a false upper outlier. At the negative boundary the IQR doubled to 1.0.

Centring quantiles and subsequently casting absolute results back to floats would reintroduce this representation problem. Instead, exploit the integer domain and fixed quantile probabilities.

For sorted observations $x_{(0)},\ldots,x_{(N-1)}$, the Type 7 quantile convention uses $h=(N-1)p$. For $p=P/100$ with $P\in{25,50,75,95}$, define:
\[
K=(N-1)P,\quad j=K\operatorname{div}100,\quad r=K\bmod100.
\]
Then the exact scaled quantile is:
\[
100Q=(100-r)x_{(j)}+r x_{(\lceil h\rceil)}.
\]

Using integer rank positions and `HUGEINT` intermediate arithmetic avoids floating-point interpolation. When the rank is integral, both endpoints are the same. Multiplying the final scaled integer by an exact decimal literal 0.01 produces a fixed-point result without decimal division.

For Tukey outliers, let $A=100Q_1$ and $B=100Q_3$. The usual fences are $Q_1-1.5\operatorname{IQR}$ and $Q_3+1.5\operatorname{IQR}$. Multiplying the inequalities by 200 yields exact comparisons:
\[
200x<2A-3(B-A),\qquad
200x>2B+3(B-A).
\]
Strict inequalities preserve the rule that a value exactly on a fence is not an outlier. A zero IQR is valid for a sufficiently concentrated distribution but it is not by itself a data quality defect.

### Representation as a Part of the Contract

| Evidence | Representation |
|---|---|
| Counts and outlier classification | Exact integer arithmetic |
| Source extrema | Binary64, exact in the supported integer domain |
| Mean and central moments | Approximate binary64 |
| Q1, median, Q3, P95 | Exact `Decimal` values, at most two fractional digits |
| IQR and fences | Decimal arithmetic, with up to three fractional digits for fences |

The above table details components of the revised descriptive profiling design that uses different numerical types for different evidence / data guarantees.

The SQL-to-Python boundary preserved the returned Decimal values, as casting them back to float would nullify the correction. JSON decimal strings preserve precision during serialisation. The revised policy is `mercatura-descriptive-v2` with profile schema version 2; the scalar equality convention is unchanged. Old v1 evidence is still to be regenerated, not relabelled as v2. Where historical documents refer to v1, they are kept as historical records and have the active version explicit.

### Numerical summary invariants

The final defensive validation increment addsed necessary relationships between computed statistics:

- The arithmetic mean lies between the population extrema.
- Standard deviation agrees with the square root of population variance, within a relative tolerance.
- A constant population has zero variance and no outliers, and a zero variance population has identical extrema under the supported integer policy.
- Standardised moments are undefined when variance is zero.
- Nonconstant population moments satisfy Pearson's inequality $\gamma_2\geq\gamma_1^2-2$ within a numerical tolerance.
- A singleton population has identical extrema

Pearson's inequality follows by applying Cauchy–Schwarz to a standardised random variable $Z$: $\operatorname{Cov}(Z,Z^2)^2\leq\operatorname{Var}(Z)\operatorname{Var}(Z^2)$. Since $E[Z]=0$ and $E[Z^2]=1$, this becomes $\gamma_1^2\leq E[Z^4]-1=\gamma_2+2$.

These checks reject impossible evidence but do not prove that the statistics were produced from the claimed source. Source fingerprinting, reconciliation and regression tests remain necessary.

### Experimental Evidence and Metamorphic Testing

An acceptance experiment was ran against DuckDB 2.0.1 on 11 December 2026. An independent high precision Python Decimal reference checked 18 populations, including translated and reversed inputs, both integer boundaries, a wide mixed sign population, true outliers, exclusive fences, duplicates, constant and singleton distributions, a zero IQR population and an empty population.

| Positive-boundary measure | Original moment query | Centred-moment query | Exact-quantile query |
|---|---:|---:|---:|
| Variance, forward order | 0.5 | 0.25 | 0.25 |
| Variance, reversed order | 0 | 0.25 | 0.25 |
| IQR | Not measured | 0 | 0.5 |
| Upper outliers | Not measured | 1 | 0 |

The final test harness reported 18/18 populations and 360/360 checks passed, including exact quantiles, fences, outlier counts, SQL/Python decimal types, JSON preservation and serialisation round trips. Central moments satisfied the experiment's 1e-12 relative/absolute tolerances, with mean tested against one ULP or 1e-12 absolute tolerance. The boundary mean still rounded by 0.5 and the wide domain variance differed from the exact reference by one unit at a magnitude of approximately $8.113\times10^{31}$. These were accepted approximate results.

Metamorphic tests evaluated mathematical relationships between transformed inputs, rather than relying exclusively on predetermined output examples. Translation and permutation tests exposed defects not covered by the original singleton boundary tests. 




