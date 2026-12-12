# 2SLS elasticity calibration (synthetic)

Same 500 held-out seeds and datasets as `montecarlo.md` (10000..10499); instrument `cost_shifter` (a noisy proxy of the generator's exogenous price driver); bond fixed effects and 2 controls; HC1 t-based 95% intervals. `DWH reject` is the share of fits where the robust Durbin-Wu-Hausman test rejects exogeneity at 5%.

| design | n | ok / seeds | bias | RMSE | mean CI width | coverage | MC SE | median first-stage F | DWH reject |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| exogenous | 200 | 500/500 | -0.0260 | 0.6878 | 2.6976 | 0.960 | 0.009 | 196 | 0.040 |
| exogenous | 1000 | 500/500 | -0.0186 | 0.3019 | 1.1771 | 0.950 | 0.010 | 993 | 0.052 |
| endogenous | 200 | 500/500 | +0.0312 | 0.7848 | 3.0227 | 0.962 | 0.009 | 194 | 0.072 |
| endogenous | 1000 | 500/500 | +0.0085 | 0.3236 | 1.3202 | 0.958 | 0.009 | 967 | 0.302 |

Reading: in the endogenous design OLS is biased (about +0.34) and its coverage falls to about 0.70 at n=1000 (`montecarlo.md`); 2SLS should be close to unbiased with coverage near 0.95. In the exogenous design 2SLS is valid but less efficient than OLS (wider intervals: the price of robustness) and the endogeneity test should reject about 5% of the time (its size). The test's power is limited when the confounded share of price variation is small, as here: failing to reject is not evidence that price is exogenous.
