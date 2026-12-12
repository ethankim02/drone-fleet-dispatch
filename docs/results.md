# Further results

[Back to the README](../README.md). Every number here comes from a CSV in
`results/`; intervals are paired over matched days (mean ± 95% t-interval).

## Protection levels

Same 30 days, each row against the same policy without protection:

| Change | STAT on time | URGENT on time | ROUTINE on time | Weighted service | p95 wait |
|---|---|---|---|---|---|
| CP-SAT rolling, protect 1 unit | +1.9 ± 1.1 pts | +0.3 ± 0.3 pts | −9.4 ± 2.7 pts | −0.0 ± 0.5 pts | +28 ± 10 min |
| CP-SAT rolling, protect 2 units | +3.6 ± 1.3 pts | +0.3 ± 0.2 pts | −33.4 ± 2.6 pts | −2.2 ± 0.7 pts | +54 ± 17 min |
| Priority rule, protect 1 unit | +2.2 ± 1.4 pts | +0.6 ± 0.6 pts | −8.1 ± 1.7 pts | +0.3 ± 0.8 pts | +9 ± 5 min |

A reserved unit only helps when a STAT order arrives at a nest with nothing
left *and* no other nest can reach the site in time. With three overlapping
nests that is rare, so the reserved unit mostly sits idle while ROUTINE orders
wait. A sparser network, or a STAT weight well above 10, would change the
answer.

## Safety margin

Plans never go below the 20% landing reserve, but the
simulator flies the *actual* wind, which can be stronger than the forecast
plus the 2 m/s planning margin. Over 30 days that happened on 1 or 2 of the
6,073-7,108 sorties each of the four main policies flew (3 for the Priority
rule with protection), lowest landing charge 19.1% (FIFO).
Counts that small can't rank the policies; what keeps them rare is the
margin, which the wind sweep under Sensitivity tests.

## What do disruptions cost, and would a demand forecast help?

I re-ran the
first 10 benchmark days with no storms, aborts, charger faults or forecast
error, every policy planning with the true wind and no margin
(`make clean-days`). These are the same requests as the benchmark days,
because demand has its own random stream. Matched day by day, disruptions
and the margin they force cost rolling CP-SAT 3.3 ± 2.7 pts of weighted
service (lower on 9 of 10 days, equal on one) and the nearest-nest rule
3.2 ± 1.9 pts (lower on all 10). On those clean days CP-SAT delivers 99.4% on
time and 99.1% weighted service, the nearest-nest rule 96.6% and 98.3%.

To price demand information I gave CP-SAT a perfect forecast: a copy that
sees every request 30 or 60 minutes before it arrives (it may plan the
sortie, and launches it once the request exists). At the same 0.5 s solver
budget per re-plan, knowing demand 30 minutes early lifts STAT on time from
98.5% to 100% (+1.5 ± 1.2 pts) and costs a little ROUTINE (−0.8 ± 1.1 pts),
for +0.8 ± 0.6 pts of weighted service (better on 6 of 10 days, never
worse). Real, but a quarter of what disruptions cost. Seeing 60 minutes
ahead gives the same STAT gain and loses more ROUTINE (−3.1 ± 3.1 pts), so
weighted service gains nothing measurable (+0.3 ± 0.8 pts). That model is
larger (2.4 s of wall time per re-plan instead of 0.6 s), and I have not
tested whether a bigger budget recovers the loss. On this network most of
the value left is in handling disruptions, not in forecasting demand.

![clean days](figures/clean_days.png)

## Sensitivity

One parameter at a time, everything else at the base case, the same 6 days at
every point (`make sensitivity`). Six days is enough to rank big effects and
too few for small ones, so the numbers below are paired differences on matched
days (mean ± 95% t-interval, priority-weighted service). These six days are
easier than the 30-day average (CP-SAT scores 97.8% weighted service on them
against 95.3% over 30 days), so read levels from the benchmark and only the
changes from here.

![sensitivity](figures/sensitivity.png)

* **Chargers are the fragile resource.** One charger fewer per nest costs
  4.7-7.4 pts for every policy, one drone fewer 1.9-4.5 pts, one pack fewer
  1.7-3.6 pts. One more of any resource gains at most 1.3 pts, so the base
  fleet sits near the knee, and a charger is the unit whose loss hurts most.
* **A higher battery reserve is close to free.** Moving the landing reserve
  anywhere from 15% to 30% changes no policy by more than 1.5 pts, and none
  of those changes is distinguishable from zero on six days.
* **Wind is absorbed until it isn't.** At 1.5x the mean wind every policy
  loses about 2 pts. At 2x the loss is concentrated: on two of the six days
  weighted service falls 6-20 pts for every policy, and on the other four it
  moves between +2 and −7 pts. Planning with forecast plus margin, fewer
  sorties fit within range (CP-SAT flies 44 fewer on day 2), and the margin
  no longer covers forecast error (2-3 landings below the reserve per
  policy, none at 1x or 1.5x).
* **Under overload the simple rule wins.** On these six days CP-SAT leads
  the nearest-nest rule by 1.5 ± 2.0 pts at base demand (more than its
  30-day lead of 0.3, so the sample flatters it). At 1.2x demand the two tie
  (−0.4 ± 2.9 pts); at 1.4x the nearest-nest rule is ahead by 4.4 ± 1.6 pts
  and wins all six days. That is at a 0.5 s deterministic budget per
  re-plan, while CP-SAT's wall time per re-plan grows from 0.9 s to 2.3 s.
  Is that the solver budget? Re-running the 1.4x days with 4x the budget
  (`make overload`; 7.9 s of wall time per re-plan) recovers 1.5 ± 1.2 pts,
  but CP-SAT still trails the rule by 2.9 ± 1.0 pts and loses all six days.
  The whole gain is URGENT on time (+4.8 ± 2.6 pts, better on all six
  days); STAT does not move (+0.1 ± 3.2) and the ROUTINE change
  (−3.2 ± 6.8) is not distinguishable from zero. So the budget explains
  about a third of the gap; I haven't isolated the rest.
* **The optimizer's lead disappears whenever the day starts short of
  capacity.** Overload is one case of a pattern. Against the nearest-nest
  rule, CP-SAT's lead of 1.5 ± 2.0 pts on these days becomes −1.0 ± 1.9 with
  one drone fewer per nest (behind on 5 of 6 days), −1.2 ± 1.7 with one
  charger fewer (behind on 4 of 6), +0.2 ± 2.4 with one pack fewer,
  −0.4 ± 2.9 at 1.2x demand and −0.8 ± 3.5 at 2x wind. None of these is
  distinguishable from zero on six days except the 1.4x demand loss, but the
  direction is consistent. My reading: when every nest is short, there is no
  spare capacity elsewhere for the plan to borrow, and a farther-nest sortie
  spends drone and pack time that the nearest nest's own queue needed. This
  is the opposite of losing aircraft mid-day
  ([engine-out sweep](validation.md)), where one nest is short and the others
  are not, and CP-SAT's lead grows. In operations I would gate the
  optimizer on fleet-wide spare capacity (charged packs and free drones
  across nests against the open queue), falling back to the nearest-nest
  rule when the margin is below what the planner was tested on. I have not
  tested such a trigger.
