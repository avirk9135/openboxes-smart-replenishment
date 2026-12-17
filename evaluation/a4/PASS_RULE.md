# Assignment 4: pass rule and acceptance criteria

Written and committed before any version was run on the test set (see the commit time).

## Module

Demand forecast for the Reorder Report: the figure for the next three months that the report
uses for one item (Forecast Service + guardrail + `MlDemandForecaster`). It predicts a number.

## Pass rule for one output

Let `actual` be the real demand of the three months after the origin and `forecast` the figure
the version uses for the item. Nobody reviews: a flagged item keeps the version's fallback.

    pass  if  |forecast - actual| <= 0.25 * actual      when actual >= 12
    pass  if  |forecast - actual| <= 3                  when actual <  12

* 25%: one order covers a quarter (lead time 30 days + review period 60 days). 25% of a quarter
  is about three weeks of demand, less than the 30-day lead time, so the next order can still
  correct the error before the shelf is empty or the excess stock expires.
* 3 units: for items that sell 0 to 11 units a quarter, a relative limit is meaningless (one
  unit can be 100%). Three units is about one box of a slow item.

## Measures

Pass rate (all cases and by group), mean absolute error (MAE), consistency over three runs,
number of fallbacks, median and slowest response time, cost per 1,000 requests.

## Minimum results for V2

| Criterion | Minimum | Reason |
|---|---|---|
| Quality: pass rate, all cases | at least V0 + 10 points | REQ-08: the AI must beat the average by 10%; less does not pay for a second service and a review queue |
| Quality: pass rate against V1 | not lower than V1 | the change must not make the module worse |
| Quality: rare cases | every rare case that V0 passes, V2 passes | A3 decision: irregular and new items keep the average |
| Quality: MAE | at most 0.9 x MAE of V0 | same 10% rule in units |
| Consistency | 32 of 32 cases with the same result in all three runs | a planner must get the same suggestion when the report is refreshed (TC-26) |
| Response time | median and slowest case at most 2 s | REQ-07: a forecast within 2 s |
