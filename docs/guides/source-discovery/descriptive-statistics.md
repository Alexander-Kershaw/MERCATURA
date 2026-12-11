# Source Discovery - Descriptive Statistics - Guide

## Objectives

The previous phase established the core data structure discoveries and useful initial sets of metrics, such as data presence, missingness, and explicit nullability against a verified source discovery catalogue. This increment serves to enrich this evidence with more statistical vigour, mostly focused around the distribution of values: repetition, uniqueness, catagorical concentrations, numerical dispertion, and statistical outliers.

This architectural boundary is strict. The source profile describes a particular data delivery under a particular policy. The profile in itself does not establish what a producer ultimately promises to deliver. A unique field for example, is a canditate key, but is not automatically formally declared as a primary key. Furthermore, an outlier is a statistical observation, but is not yet qualified as an automatic data quality violation. 

Mercatura delegates analyical computation to DuckDB while Python owns data policy, provenance, validated evidence models, and reconciliation, rather than reimplementing database aggregation algorithms.

See the below architectural summary:

```mermaid
---
config:
  theme: dark
---
flowchart TD
    subgraph Inputs ["1. Inputs"]
        direction LR
        A([Verified discovery catalogue])
        B([Descriptive policy])
    end

    subgraph Ingestion ["2. Ingestion & Materialization"]
        C[[Presence profile and source verification]]
        D[(Materialized JSON records)]
        C -->|Verified stream| D
    end

    subgraph Analysis ["3. Parallel Statistical Analysis"]
        direction TB
        subgraph Categorical ["Categorical / Scalar Track"]
            E(Scalar frequency aggregation) -->|Frequency tables| G(Cardinality, entropy and HHI)
        end
        subgraph Numeric ["Numeric Track"]
            F(Explicitly selected integer fields) -->|Integer arrays| H(Moments, quantiles and Tukey fences)
        end
    end

    subgraph Verification ["4. Reconciliation & Output"]
        I[[Reconcile evidence]]
        J{{Final fingerprint verification}}
        K([Descriptive profile])
        I -->|Unified summary| J
        J -->|Hash match| K
    end

    %% Cross-stage connections with edge labels
    A -->|Source metadata| C
    B -->|Rules & thresholds| C
    D -->|Scalar values| E
    D -->|Policy-selected ints| F
    G -->|Distribution metrics| I
    H -->|Numeric bounds| I

    %% Dark-mode friendly accent classes
    classDef inputNode fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff
    classDef dataNode fill:#0c4a6e,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef processNode fill:#1e293b,stroke:#94a3b8,stroke-width:1.5px,color:#f8fafc
    classDef verifyNode fill:#451a03,stroke:#fbbf24,stroke-width:2px,color:#fef3c7
    classDef outputNode fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    class A,B inputNode
    class D dataNode
    class C,E,F,G,H,I processNode
    class J verifyNode
    class K outputNode

    %% Subtle dark styling for subgraph containers
    style Inputs fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Ingestion fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Analysis fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Categorical fill:#111827,stroke:#1e293b,color:#cbd5e1
    style Numeric fill:#111827,stroke:#1e293b,color:#cbd5e1
    style Verification fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
```

The implemented entry point is `describe_dataset` in `mercatura.profiling.descriptive`. The descriptive policy `DescriptivePolicy` is in `descriptive_schema.py` and selects numerical fields and the underlying presence policy. The existing discovery catalogue is what supplies the dataset identity and structural context.

## Frequency Statistics and Information Theory

For a scalar field, let $N$ be the number of non-null observations, $D$ the number of distinct values, $S$ the number of values occurring exactly once, and $f_i$ the count for category $i$. The empirical probability is $p_i=f_i/N$.

| Statistic | Definition | Interpretation |
|---|---|---|
| Relative cardinality | $D/N$ | Diversity relative to the observed population |
| Singleton rate | $S/N$ | Fraction of observations with no repeated value |
| Duplicate excess | $N-D$ | Observations beyond one representative per value |
| Duplicate-participating rows | $N-S$ | Observations belonging to repeated-value groups |
| Dominance | $\max_i f_i/N$ | Share of the most frequent value |
| Shannon entropy | $-\sum_i p_i\log_2 p_i$ | Uncertainty in bits |
| Normalised entropy | $H/\log_2 D$ | Evenness relative to a uniform distribution on observed categories |
| HHI | $\sum_i p_i^2$ | Probability that two independent draws with replacement have the same value |

Each of these metrics have different responsibilities and enrich knowledge of the data in distinct ways. Cardinality measures the support size, entropy and HHI measure the allocation of observations accross that support. HHI is not its reciprocal: $1/HHI$ is an effective number of categories. For a uniform distribution over $D$ categories, entropy is $\log_2 D$, normalised entropy is one (when $D>1$), and HHI is $1/D$.

Take the population A, A, A, B, B, C, D. There are seven observations, four distinct values and two singletons. Duplicate excess is three and five observations belong to repeated groups. The HHI is $(9+4+1+1)/49=15/49$. This is one of the independently calculable test cases used in the implemented descriptive suite.

The equality policy `duckdb-json-type-and-text-v1` is used to deliberately distinguishes JSON physical types and text representations. For instance, a JSON string "1" and a JSON number 1 must not collapse into a single category. Logical equivalence is another concern, which will be handled in later implementations.

An empty non-null population has no empirical probability distribution: relative cardinality, entropy and HHI are undefined. A constant non-empty population has entropy zero and HHI one, while normalised entropy is undefined because $\log_2 1=0$.

## Extracted Evidence

| Field | Distinct | Normalised entropy | HHI |
|---|---:|---:|---:|
| Payment `payment_id` | 240,837 | 1.000000 | 0.000004 |
| Payment `payment_method` | 3 | 0.779049 | 0.469678 |
| Payment `payment_status` | 3 | 0.385959 | 0.791805 |
| Payment `attempt_number` | 3 | 0.285849 | 0.847446 |
| Order `order_status` | 2 | 0.219332 | 0.932273 |

Above are some core extracted evidence snippets. Some observations:

- The three payment fields with identical distinct counts exhibit different distributions.

- Low entropy is not necessarily bad, a payment system dominated by successful transaction outcomes may be operating correctly.

- Conversely, identifier entropy near its maximum is expected when identifies are unique.

- The `reservation_status` field was consistent across 191,850 observations, whereas `release_date` had no non-null observations. Both cases are represented distinctly. Whether the absense of releases is legitimate would ultimately depend on lifecycle semantics, but not solely on the supporting statistics.


#### Complete Descriptive Statistics Test Run Outputs

```bash
=======================================================================================================================================
DESCRIPTIVE PROFILE: payments.payment_attempts
=======================================================================================================================================
Records: 240,837
Fields: 27
Engine: 2.0.1
Policy: mercatura-descriptive-v1
Equality policy: duckdb-json-type-and-text-v1
Execution time: 9.0124s

SCALAR FREQUENCY STATISTICS
---------------------------------------------------------------------------------------------------------------------------------------
FIELD                             NON-NULL    DISTINCT   SINGLETON    MAX FREQ    REL CARD     ENTROPY    NORM ENT         HHI
amount                             240,837      86,548      53,423         170    0.359363   15.223193    0.928175    0.000073
attempt_number                     240,837           3           0     221,000    0.000012    0.453061    0.285849    0.847446
authentication_result              240,837           5           0      97,671    0.000021    1.910636    0.822866    0.304794
authorized_at                      221,000     220,685     220,370           2    0.998575   17.750836    0.999955    0.000005
bank_payment_rail                   15,188           8           0       3,572    0.000527    2.819844    0.939948    0.156751
captured_at                        213,244     212,951     212,658           2    0.998626   17.699398    0.999957    0.000005
card_funding_type                  140,691           3           0      87,240    0.000021    1.143045    0.721181    0.501530
card_last_four                     140,691       9,996          17          54    0.071049   13.145917    0.989372    0.000120
card_network                       140,691           7           0      71,579    0.000050    1.749358    0.623134    0.378698
card_presence                      140,691           2           0      84,787    0.000014    0.969381    0.969381    0.521073
currency                           240,837           9           0      59,933    0.000037    2.897362    0.914016    0.153468
decline_reason                      19,837           4           0       8,019    0.000202    1.843632    0.921816    0.301059
decline_type                        19,837           1           0      19,837    0.000050    0.000000         N/A    1.000000
declined_at                         19,837      19,833      19,829           2    0.999798   14.275503    0.999992    0.000050
entry_mode                         240,837           5           0      84,958    0.000021    2.101833    0.905210    0.256353
initiated_at                       240,837     240,503     240,169           2    0.998613   17.874924    0.999957    0.000004
market_code                        240,837          11           0      41,546    0.000046    3.271183    0.945584    0.114319
order_id                           240,837     221,000     203,460           3    0.917633   17.705764    0.997301    0.000005
payment_id                         240,837     240,837     240,837           1    1.000000   17.877698    1.000000    0.000004
payment_method                     240,837           3           0     140,691    0.000012    1.234764    0.779049    0.469678
payment_reference                  240,837     240,837     240,837           1    1.000000   17.877698    1.000000    0.000004
payment_status                     240,837           3           0     213,244    0.000012    0.611731    0.385959    0.791805
payment_token                      225,649     126,248      75,501          27    0.559488   16.639149    0.981898    0.000013
processor                          240,837           3           0     168,576    0.000012    1.156396    0.729605    0.540050
processor_reference                240,837     240,837     240,837           1    1.000000   17.877698    1.000000    0.000004
voided_at                            7,756       7,756       7,756           1    1.000000   12.921097    1.000000    0.000129
wallet_provider                     84,958          10           0      21,091    0.000118    2.988382    0.899593    0.148013

NUMERICAL STATISTICS
--------------------------------------------------------------------------------

Field: attempt_number
Numerical observations: 240,837
Minimum                                   1.000000
Maximum                                   3.000000
Mean                                      1.091904
Population variance                       0.102533
Population standard deviation             0.320208
Q1                                        1.000000
Median                                    1.000000
Q3                                        1.000000
P95                                       2.000000
Population skewness                       3.657530
Population excess kurtosis               13.742794
Interquartile range                       0.000000
Lower fence                               1.000000
Upper fence                               1.000000
Lower outliers                                   0
Upper outliers                              19,837
Total outliers                              19,837
Outlier rate                              0.082367

=======================================================================================================================================
DESCRIPTIVE PROFILE: oms.orders
=======================================================================================================================================
Records: 221,000
Fields: 12
Engine: 2.0.1
Policy: mercatura-descriptive-v1
Equality policy: duckdb-json-type-and-text-v1
Execution time: 1.8458s

SCALAR FREQUENCY STATISTICS
---------------------------------------------------------------------------------------------------------------------------------------
FIELD                             NON-NULL    DISTINCT   SINGLETON    MAX FREQ    REL CARD     ENTROPY    NORM ENT         HHI
cancelled_at                         7,756       1,094          14          20    0.141052    9.971296    0.987707    0.001069
channel                            221,000           3           0     112,260    0.000014    1.469565    0.927192    0.386599
currency                           221,000           9           0      55,000    0.000041    2.897368    0.914018    0.153457
customer_id                        221,000      41,784       7,858          51    0.189068   14.825107    0.965763    0.000047
market_code                        221,000          11           0      38,000    0.000050    3.271151    0.945575    0.114310
order_date                         221,000       1,096           0         293    0.004959   10.077495    0.997966    0.000938
order_id                           221,000     221,000     221,000           1    1.000000   17.753687    1.000000    0.000005
order_number                       221,000     221,000     221,000           1    1.000000   17.753687    1.000000    0.000005
order_status                       221,000           2           0     213,244    0.000009    0.219332    0.219332    0.932273
order_total                        221,000      86,548      57,986         156    0.391620   15.244261    0.929459    0.000072
store_code                         112,260          66           0       3,229    0.000588    5.982160    0.989704    0.016464
store_id                           112,260          66           0       3,229    0.000588    5.982160    0.989704    0.016464

NUMERICAL STATISTICS
--------------------------------------------------------------------------------

=======================================================================================================================================
DESCRIPTIVE PROFILE: oms.order_items
=======================================================================================================================================
Records: 406,468
Fields: 10
Engine: 2.0.1
Policy: mercatura-descriptive-v1
Equality policy: duckdb-json-type-and-text-v1
Execution time: 3.0812s

SCALAR FREQUENCY STATISTICS
---------------------------------------------------------------------------------------------------------------------------------------
FIELD                             NON-NULL    DISTINCT   SINGLETON    MAX FREQ    REL CARD     ENTROPY    NORM ENT         HHI
assortment_id                      406,468       4,378          35         665    0.010771   11.493806    0.950211    0.000464
line_number                        406,468           5           0     221,000    0.000012    1.626157    0.700348    0.391805
line_total                         406,468      19,712       4,243         584    0.048496   12.729175    0.892224    0.000266
order_id                           406,468     221,000     106,105           5    0.543708   17.558695    0.989017    0.000006
order_item_id                      406,468     406,468     406,468           1    1.000000   18.632782    1.000000    0.000002
price_id                           406,468       8,337         304         665    0.020511   12.123396    0.930757    0.000337
product_id                         406,468         500           0       3,327    0.001230    8.615081    0.960884    0.003056
quantity                           406,468           4           0     341,845    0.000010    0.808571    0.404285    0.721002
sku                                406,468         500           0       3,327    0.001230    8.615081    0.960884    0.003056
unit_price                         406,468       7,751         269         700    0.019069   12.014789    0.929925    0.000363

NUMERICAL STATISTICS
--------------------------------------------------------------------------------

Field: quantity
Numerical observations: 406,468
Minimum                                   1.000000
Maximum                                   4.000000
Mean                                      1.217734
Population variance                       0.306470
Population standard deviation             0.553597
Q1                                        1.000000
Median                                    1.000000
Q3                                        1.000000
P95                                       2.000000
Population skewness                       2.779673
Population excess kurtosis                7.713535
Interquartile range                       0.000000
Lower fence                               1.000000
Upper fence                               1.000000
Lower outliers                                   0
Upper outliers                              64,623
Total outliers                              64,623
Outlier rate                              0.158987

=======================================================================================================================================
DESCRIPTIVE PROFILE: fulfilment.inventory_reservations
=======================================================================================================================================
Records: 191,850
Fields: 17
Engine: 2.0.1
Policy: mercatura-descriptive-v1
Equality policy: duckdb-json-type-and-text-v1
Execution time: 4.8433s

SCALAR FREQUENCY STATISTICS
---------------------------------------------------------------------------------------------------------------------------------------
FIELD                             NON-NULL    DISTINCT   SINGLETON    MAX FREQ    REL CARD     ENTROPY    NORM ENT         HHI
allocation_id                      191,850     191,850     191,850           1    1.000000   17.549619    1.000000    0.000005
assortment_id                      191,850       4,317          73         309    0.022502   11.482945    0.950904    0.000466
consumed_date                      191,850       1,096           0         312    0.005713   10.071113    0.997334    0.000946
fulfilment_request_id              191,850     191,844     191,838           2    0.999969   17.549557    0.999999    0.000005
market_code                        191,850          11           0      32,755    0.000057    3.278831    0.947795    0.113069
order_id                           191,850     104,575      50,399           5    0.545087   16.479354    0.988316    0.000012
order_item_id                      191,850     191,844     191,838           2    0.999969   17.549557    0.999999    0.000005
product_id                         191,850         497           3       1,611    0.002591    8.605910    0.960792    0.003077
released_date                            0           0           0           0         N/A         N/A         N/A         N/A
reservation_id                     191,850     191,850     191,850           1    1.000000   17.549619    1.000000    0.000005
reservation_status                 191,850           1           0     191,850    0.000005    0.000000         N/A    1.000000
reserved_date                      191,850       1,096           0         312    0.005713   10.071113    0.997334    0.000946
reserved_quantity                  191,850           4           0     161,469    0.000021    0.804981    0.402491    0.722108
sku                                191,850         497           3       1,611    0.002591    8.605910    0.960792    0.003077
warehouse_assortment_id            191,850       4,495          95         309    0.023430   11.508194    0.948417    0.000462
warehouse_code                     191,850          31           0      10,083    0.000162    4.920584    0.993215    0.033840
warehouse_id                       191,850          31           0      10,083    0.000162    4.920584    0.993215    0.033840

NUMERICAL STATISTICS
--------------------------------------------------------------------------------

Field: reserved_quantity
Numerical observations: 191,850
Minimum                                   1.000000
Maximum                                   4.000000
Mean                                      1.215872
Population variance                       0.303240
Population standard deviation             0.550673
Q1                                        1.000000
Median                                    1.000000
Q3                                        1.000000
P95                                       2.000000
Population skewness                       2.803599
Population excess kurtosis                7.911885
Interquartile range                       0.000000
Lower fence                               1.000000
Upper fence                               1.000000
Lower outliers                                   0
Upper outliers                              30,381
Total outliers                              30,381
Outlier rate                              0.158358

=======================================================================================================================================
DESCRIPTIVE PROFILE: wms.inventory_movements
=======================================================================================================================================
Records: 823,107
Fields: 16
Engine: 2.0.1
Policy: mercatura-descriptive-v1
Equality policy: duckdb-json-type-and-text-v1
Execution time: 14.6135s

SCALAR FREQUENCY STATISTICS
---------------------------------------------------------------------------------------------------------------------------------------
FIELD                             NON-NULL    DISTINCT   SINGLETON    MAX FREQ    REL CARD     ENTROPY    NORM ENT         HHI
assortment_id                      823,107       4,385           9       1,165    0.005327   11.589529    0.957942    0.000424
event_date                         823,107       1,166           0       6,494    0.001417   10.098565    0.991285    0.000966
inventory_location_id              823,107         155           0      20,166    0.000188    6.602930    0.907479    0.011918
location_code                      823,107         155           0      20,166    0.000188    6.602930    0.907479    0.011918
market_code                        823,107          11           0     131,047    0.000013    3.318012    0.959121    0.108646
movement_group_id                  823,107     294,179      22,906           3    0.357401   18.129221    0.997957    0.000004
movement_id                        823,107     823,107     823,107           1    1.000000   19.650720    1.000000    0.000001
movement_sequence                  823,107           3           0     294,179    0.000004    1.582796    0.998633    0.334339
movement_type                      823,107          12           0     191,850    0.000015    2.729535    0.761385    0.182994
product_id                         823,107         500           0       6,277    0.000607    8.654074    0.965233    0.002908
quantity_delta                     823,107       1,050          22     336,346    0.001276    4.298566    0.428307    0.222814
sku                                823,107         500           0       6,277    0.000607    8.654074    0.965233    0.002908
source_reference_id                823,107     294,179      22,906           3    0.357401   18.129221    0.997957    0.000004
source_reference_type              823,107           5           0     575,550    0.000006    1.182804    0.509406    0.548092
warehouse_code                     823,107          31           0      39,151    0.000038    4.934231    0.995970    0.033196
warehouse_id                       823,107          31           0      39,151    0.000038    4.934231    0.995970    0.033196

NUMERICAL STATISTICS
--------------------------------------------------------------------------------

Field: quantity_delta
Numerical observations: 823,107
Minimum                                -912.000000
Maximum                                 912.000000
Mean                                      9.739802
Population variance                    5797.198148
Population standard deviation            76.139334
Q1                                       -1.000000
Median                                   -1.000000
Q3                                        1.000000
P95                                     144.000000
Population skewness                       0.863698
Population excess kurtosis               14.055783
Interquartile range                       2.000000
Lower fence                              -4.000000
Upper fence                               4.000000
Lower outliers                              65,803
Upper outliers                             137,513
Total outliers                             203,316
Outlier rate                              0.247010

================================================================================
EXECUTION SUMMARY
================================================================================
payments.payment_attempts                          9.0124s
oms.orders                                         1.8458s
oms.order_items                                    3.0812s
fulfilment.inventory_reservations                  4.8433s
wms.inventory_movements                           14.6135s

```


## Numerical Applicability and Population Statistics

The policy explicitly requies numerical selection of declared integer fields, and does not coerce all numeric-adjacent looking text into floating point values. Integer identifies, decimal strings, timestamps, and monetary values are not automatically suitable measures.

The tested conservative integer boundary is $-(2^{53}-1)\le x\le 2^{53}-1$; intermediate floating-point calculations still require numerical tolerance.

For a finite observed population of $N$ values, the population mean and variance are:

\[
\mu=\frac{1}{N}\sum_i x_i,\qquad
\sigma^2=\frac{1}{N}\sum_i(x_i-\mu)^2.
\]
Population standard deviation is $\sigma=\sqrt{\sigma^2}$. Population variance uses $N$, not the sample-variance denominator $N-1$. The objective here is descriptive evidence about the delivered population, not an unbiased estimate of an unknown population variance.

The central moments $m_k=N^{-1}\sum_i(x_i-\mu)^k$ define population skewness $m_3/\sigma^3$ and excess kurtosis $m_4/\sigma^4-3$ when dispersion is non-zero. Positive skewness indicates greater right-tail asymmetry; excess kurtosis measures the standardised fourth moment relative to a normal distribution. Neither is a direct count of anomalies. For zero variance, these standardised moments are undefined.

For the test population (1, 2, 3, 4), the mean is 2.5, population variance is 1.25, skewness is zero and excess kurtosis is −1.36. Continuous linear-interpolation quantiles give Q1=1.75, median=2.5, Q3=3.25 and P95=3.85. The tests compare floating point results using tolerances rather than exact equality.

Monetary fields received scalar frequency profiles but no numerical summaries. Decimal parsing, precision and scale are explicit; currency aware analysis is a separate semantic requirement. An exact mean of mixed GBP, EUR and JPY amounts is not necessarily going to be a useful financial metric.

## Tukey Fences and the Issue of Zero-IQR 

The interquartile range is $IQR=Q_3-Q_1$. The policy classifies observations strictly below $Q_1-1.5IQR$ or strictly above $Q_3+1.5IQR$ as statistical outliers. Values exactly on the fences are not considered outliers.

| Selected field | Mean | Population SD | Skewness | Excess kurtosis | IQR | Outlier rate |
|---|---:|---:|---:|---:|---:|---:|
| `attempt_number` | 1.091904 | 0.320208 | 3.657530 | 13.742794 | 0 | 8.24% |
| `quantity` | 1.217734 | 0.553597 | 2.779673 | 7.713535 | 0 | 15.90% |
| `reserved_quantity` | 1.215872 | 0.550673 | 2.803599 | 7.911885 | 0 | 15.84% |
| `quantity_delta` | 9.739802 | 76.139334 | 0.863698 | 14.055783 | 2 | 24.70% |

An experiment on the order-item dataset independently reproduced the source profilers 64,623 outliers:

| Quantity | Frequency | Global fence classification |
|---|---:|---|
| 1 | 341,845 | Within fences |
| 2 | 44,534 | Upper outlier |
| 3 | 16,299 | Upper outlier |
| 4 | 3,790 | Upper outlier |

**Actual extracted results:**

```bash
  QUANTITY      FREQUENCY  CLASSIFICATION
------------------------------------------------------------
         1        341,845  WITHIN_FENCES
         2         44,534  UPPER_OUTLIER
         3         16,299  UPPER_OUTLIER
         4          3,790  UPPER_OUTLIER
```

Because Q1=Q3=1, both fences equal one. Every quantity above one is flagged. However, Purchasing multiple units is not inherently invalid, in fact it is probably quite common; the statistical procedure is working as defined on a highly concentrated discrete distribution.

```mermaid
---
config:
  theme: dark
---
flowchart TD
    subgraph Observation ["1. Anomaly Detection"]
        A([Observed quantity]) -->|Metric stream| B(Statistical fence)
        B -->|Threshold breach| C[(Outlier evidence)]
    end

    subgraph Governance ["2. Semantic Review"]
        D[[Context and business semantics]]
        E{{Candidate rule for review}}
        D -->|Draft constraint| E
    end

    subgraph Enforcement ["3. Contract & Execution"]
        F([Approved contract])
        G[[Quality enforcement]]
        F -->|Active SLA| G
    end

    %% Cross-stage connections
    C -->|Anomaly payload| D
    E -->|Sign-off| F

    %% Dark-mode friendly accent classes
    classDef inputNode fill:#1e1b4b,stroke:#818cf8,stroke-width:2px,color:#e0e7ff
    classDef dataNode fill:#0c4a6e,stroke:#38bdf8,stroke-width:2px,color:#e0f2fe
    classDef processNode fill:#1e293b,stroke:#94a3b8,stroke-width:1.5px,color:#f8fafc
    classDef verifyNode fill:#451a03,stroke:#fbbf24,stroke-width:2px,color:#fef3c7
    classDef outputNode fill:#064e3b,stroke:#34d399,stroke-width:2px,color:#d1fae5

    class A inputNode
    class C dataNode
    class B,D,G processNode
    class E verifyNode
    class F outputNode

    %% Subtle dark styling for subgraph containers
    style Observation fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Governance fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8
    style Enforcement fill:#0f172a,stroke:#334155,stroke-dasharray: 4 4,color:#94a3b8

```

For now the Tukey calculation is being retained. A later interpretation layer can be used to qualify any zero-IQR results and effectively distinguish outliers and contextual anomalies, and contract violations. These are exploratory statistics, rather than rejection rules, and therefore rejection rules are done independently of these descriptive statistics (although may take some inspiration depending on the data context).

## Marginal VS Conditional Distributions

`wms.inventory_movements.quantity_delta` was tested, the global fences are [-4, 4]. The 203,316 observations outside those fences represent 24.70% of the observed dataset. The grouped experiment demonstrates why the marginal distribution alone is insufficient.

```bash
MOVEMENT TYPE                   COUNT       MIN       MAX        MEAN      STDDEV        Q1    MEDIAN        Q3        NET QTY
------------------------------------------------------------------------------------------------------------------------------
DISPATCH                      191,850        -4        -1       -1.22        0.55     -1.00     -1.00     -1.00       -233,265
OPENING_BALANCE                 5,938         2       116       26.37       14.89     16.00     23.00     33.00        156,556
PICK_IN                       191,850         1         4        1.22        0.55      1.00      1.00      1.00        233,265
PICK_OUT                      191,850        -4        -1       -1.22        0.55     -1.00     -1.00     -1.00       -233,265
PUTAWAY_IN                     65,805         3       912      122.75       97.29     52.00     96.00    166.00      8,077,752
PUTAWAY_OUT                    65,805      -912        -3     -122.75       97.29   -166.00    -96.00    -52.00     -8,077,752
QUARANTINE_IN                   3,734         1         4        1.15        0.46      1.00      1.00      1.00          4,308
RECEIPT                        65,805         3       912      122.75       97.29     52.00     96.00    166.00      8,077,752
RESTOCK_IN                      9,884         1         4        1.17        0.49      1.00      1.00      1.00         11,548
RETURN_RECEIPT                 15,293         1         4        1.16        0.48      1.00      1.00      1.00         17,809
RETURN_TRANSFER_OUT            13,618        -4        -1       -1.16        0.48     -1.00     -1.00     -1.00        -15,856
WRITE_OFF                       1,675        -4        -1       -1.17        0.46     -1.00     -1.00     -1.00         -1,9
```

**Selected Groups:**

| Movement type | Records | Min | Median | Max | Net quantity |
|---|---:|---:|---:|---:|---:|
| DISPATCH | 191,850 | −4 | −1 | −1 | −233,265 |
| OPENING_BALANCE | 5,938 | 2 | 23 | 116 | 156,556 |
| PICK_IN | 191,850 | 1 | 1 | 4 | 233,265 |
| PICK_OUT | 191,850 | −4 | −1 | −1 | −233,265 |
| RECEIPT | 65,805 | 3 | 96 | 912 | 8,077,752 |
| PUTAWAY_IN | 65,805 | 3 | 96 | 912 | 8,077,752 |
| PUTAWAY_OUT | 65,805 | −912 | −96 | −3 | −8,077,752 |

The selected groups are shown above in the table. The experiment covered all 12 movement types. A receipt of 200 lies outside of the global fences, but its group quartiles are 52 and 166, giving conditional fences of -119 and 337. It is within those conditional fences. Importantly, neither of these results fundamentally establishes a business validity constraint.

The law of total varience separates these effects:

\[
\operatorname{Var}(X)=E[\operatorname{Var}(X\mid G)]+\operatorname{Var}(E[X\mid G]).
\]
The overall variance includes both variation within movement types and variation between their means. Conditional profiling is explicitly reserved for a later increment; this experiment motivates it without embedding warehouse specific knowledge in the descriptive engine.

Aggregate reconciliations also reveal that PICK_IN and PICK_OUT cancel, as do PUTAWAY_IN and PUTAWAY_OUT. Payments reconcile at aggregate count level: 240,837 attempts = 221,000 authorised timestamp observations + 19,837 declined timestamp observations; 221,000 = 213,244 captured + 7,756 voided timestamp observations. These identities do not prove mutually exclusive row-level lifecycles or valid relationships. Group-level checks and joins will be needed. Six excess reservation observations relative to distinct request IDs and order item IDs are an investigation candidate, not a confirmed defect.

## Execution Cost and Engineering Trade-Offs

The experiments used the canonical simulation `sim_v1_92d882c0b48f27782fa1`, catalogue `5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963`, the reported DuckDB engine version 2.0.1, `mercatura-descriptive-v1`, and `ProfilingPolicy(threads=2)`.

| Dataset | Rows | Fields | Elapsed seconds |
|---|---:|---:|---:|
| payments.payment_attempts | 240,837 | 27 | 9.0124 |
| oms.orders | 221,000 | 12 | 1.8458 |
| oms.order_items | 406,468 | 10 | 3.0812 |
| fulfilment.inventory_reservations | 191,850 | 17 | 4.8433 |
| wms.inventory_movements | 823,107 | 16 | 14.6135 |
| Total | 1,883,262 | 82 | 33.4012 overall |


The selected datasets represent approximately 63.5% of the canonical source estate by record count. Overall throughput was approximately 56,383 records per second. This is an observed end-to-end rate, not an isolated DuckDB operator benchmark.

The previous increments was a presence only experiment recorded 6.7273, 2.7446 and 8.3722 seconds for payments, reservations and movements respectively. Relative to those observations, descriptive profiling took about 34%, 76% and 75% longer. These are comparisons between individual runs, not controlled estimates of incremental computational cost.

Exact grouping requires tracking distinct values and frequencies; memory pressure can grow with cardinality and value widths. Materialising JSON records avoids repeatedly invoking the external file reader, but does not remove field extraction or aggregation costs. I have not measured individual operators, peak memory, caching effects or run-to-run variance. Optimisation belongs primarily to later increments, where exact and approximate algorithms, typed projections and columnar formats can be compared under controlled conditions.

## Verification

This increment included a test suite of automated unit tests, including 48 test functions and 75 parameterised cases, covering scalar equality, moments, empty and constant populations, unsafe conversions, source mutation detection, and evidence reconciliation. All tests passed.

The next increment is expected to introduce exact decimal representation, precision and scale, international monetary value conventions, temporal parsing, controlled vocabularies, and the distinction between physical compatibility and logical validity. This is another extention of the descriptive evidence which investigates something like the following: A JSON string may be physically valid, but may be logically invalid when considering amounts, or timestamps for example.

The projected future ontology layer and ODCS contracts can consume this evidence, but the statistical observations, and the planned logical parsing results still are to remain distinct from explicit approved data guarantees.

---