# Elasticity estimator calibration (synthetic)

500 held-out seeds per cell (10000..10499); 4 bonds with bond fixed effects and 2 controls; HC3 t-based 95% intervals. Coverage is among successful fits; the failure count is shown. Monte Carlo SE of a coverage estimate is sqrt(p(1-p)/n_ok).

| design | n | true beta | ok / seeds | bias | RMSE | mean CI width | coverage | MC SE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| exogenous | 200 | -1.5 | 500/500 | -0.0090 | 0.4738 | 1.9440 | 0.968 | 0.008 |
| exogenous | 1000 | -1.5 | 500/500 | -0.0044 | 0.2088 | 0.8351 | 0.952 | 0.010 |
| heteroskedastic | 200 | -1.5 | 500/500 | -0.0246 | 1.3700 | 5.6828 | 0.960 | 0.009 |
| heteroskedastic | 1000 | -1.5 | 500/500 | -0.0228 | 0.6286 | 2.5141 | 0.944 | 0.010 |
| endogenous | 200 | -1.5 | 500/500 | +0.3491 | 0.6560 | 2.1620 | 0.902 | 0.013 |
| endogenous | 1000 | -1.5 | 500/500 | +0.3390 | 0.4122 | 0.9282 | 0.698 | 0.021 |

Reading: exogenous/heteroskedastic designs should cover near 0.95 with small bias. The endogenous design is deliberately confounded (an unobserved demand shock moves both price and quantity): OLS is biased and its interval covers far less than 95%, i.e. a narrow interval is not evidence of causality.
