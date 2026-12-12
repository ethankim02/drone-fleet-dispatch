# Medical drone fleet dispatch & charging optimization

A rolling-horizon **CP-SAT** dispatcher for a hub-and-spoke medical drone network,
stress-tested in a **discrete-event simulator** with storms, in-flight aborts,
charger faults and wind forecast error, and benchmarked against the dispatch
rules an operations team would actually run.

The question is the one a mission-ops lead asks all day: *a STAT blood order
just came in, three nests have different numbers of drones, charged packs and
free chargers. Which nest flies it, when, and what does that do to everything
else in the queue?*

## What I found

1. **The greedy "STAT first" rule loses because of where it flies from, not
   what it flies first.** It launches from whichever nest has a drone and a
   charged pack *right now*, so 48% of its sorties come from a farther nest,
   each one 13 km longer each way than flying from the nearest nest. Longer
   flights keep packs off the shelf longer (flight + recharge), which starves
   the next request. ROUTINE on-time falls to 71%.
2. **The optimizer found the fix, and most of the fix is one rule.** CP-SAT
   rolling beats the Priority rule on 29 of 30 days and ties the other
   (+13.2 pts on-time, +5.1 pts weighted service). Adding one line to the
   Priority rule, *fly from the nearest nest unless waiting would miss the
   deadline*, gets the same weighted service (95.0% vs 95.3%, difference
   +0.3 ± 0.7 pts; CP-SAT ahead on 17 days, behind on 12) with 6.1 pts less
   drone utilization.
3. **What the optimizer still adds is ROUTINE throughput, not priority.**
   On its own objective, priority-weighted service, CP-SAT only ties the
   nearest-nest rule (+0.3 ± 0.7 pts), and on STAT it is no better (92.0%
   vs 93.1%, −1.1 ± 1.2 pts). Its extra +2.5 ± 0.8 pts of on-time
   deliveries (better on 25 of 30 days) are almost all ROUTINE (+5.4 pts).
   They come from planning all three nests at once: it flies 17% of sorties
   from a farther nest (7.5 km extra when it does), accepting a longer
   flight where the plan has the nearer nest's drones or packs booked, a
   trade a fixed rule cannot weigh. That is the case for running it as the
   planner, and as the tool that tells you which simple rule to deploy
   where it can't run.
4. **Holding capacity back for STAT orders is a trade, not a free win.** A
   protection level (ROUTINE may not take a nest's last drone or pack) buys
   +1.9 pts of STAT on-time and costs 9.4 pts of ROUTINE. At a 10:1 weight
   the two cancel (weighted service −0.0 ± 0.5 pts); protecting two units
   costs 33 pts of ROUTINE for +3.6 pts of STAT. Worth it only if a late
   STAT is valued at well over ten late ROUTINE orders.
5. **Real flights (CMU ALFA) support the planning margin, but not the
   abort model.** Across 39 real autonomous flights, 8% of 10-second windows
   flew more than 2 m/s slower than planned from the takeoff wind (95% CI
   3–14%). So the 2 m/s margin covers most, not all, single legs. After an
   engine cut, the aircraft glided 7.4 m per metre of height (23 flights),
   about 0.9 km from 120 m. The benchmark's assumption that every abort flies
   home is therefore optimistic for propulsion faults. If all 1.5% of aborts
   were propulsion losses, rolling CP-SAT would lose 2.0 ± 0.8 pts of weighted
   service. At a 4.5% abort rate it would lose 11.0 ± 2.0 pts. The policy
   ranking does not change, and CP-SAT's lead over the nearest-nest rule
   grows as aircraft are lost. A wind that changes mid-sortie by ALFA's 90-s
   amounts leaves the service unchanged, but landings below the reserve go
   from 1–2 in 30 days to 7–27, depending on the policy.

![schedule](docs/figures/schedule_example.png)

*Day 13 of the benchmark, picked automatically because its gap between CP-SAT
and the Priority rule is the median of the 30 days. Same requests, same aborts:
the Priority rule leaves 39 of 250 requests late or missed, the nearest-nest
rule 9 and the optimizer 6. Hatched bars are sorties flown from a farther
nest than the nearest one. Day 13 had no storm; storm days are in the
dashboard.*

## Results

30 simulated operating days (08:00-20:00, ~240 requests/day, 12 drones,
3 nests). Every policy sees the **same** demand, weather, charger faults and
in-flight aborts (common random numbers, keyed by request and attempt).

| Policy | On time, all | STAT (30 min SLA) | ROUTINE (180 min) | Priority-weighted service | p95 request→delivery (delivered, incl. late) | Drone utilization | Landings below 20% reserve (30 days) |
|---|---|---|---|---|---|---|---|
| FIFO | 82.9% | 34.5% | 99.6% | 62.4% | 66 min | 68% | 2 |
| Priority (STAT first, then earliest deadline) | 83.8% | 89.0% | 70.6% | 90.2% | 163 min | 70% | 1 |
| **Priority + nearest nest** (one-line rule) | 94.5% | 93.1% | 92.2% | 95.0% | 130 min | 57% | 1 |
| **CP-SAT rolling** | 97.0% | 92.0% | 97.6% | 95.3% | 111 min | 63% | 2 |

FIFO's short p95 is not a win: it misses 65% of STAT deadlines, and an order
that expires undelivered has no delivery time to count. Misses are in the
on-time columns.

Paired differences over the same 30 days (mean ± 95% t-interval; the last
column counts days on the *on-time* metric):

| Comparison | On time, all | Weighted service | ROUTINE on time | p95 wait | Days better / equal / worse (on time) |
|---|---|---|---|---|---|
| CP-SAT rolling − Priority | +13.2 ± 1.4 pts | +5.1 ± 0.8 pts | +27.0 ± 3.4 pts | −52 ± 14 min | 29 / 1 / 0 |
| Nearest nest − Priority | +10.7 ± 1.5 pts | +4.8 ± 0.8 pts | +21.6 ± 3.6 pts | −32 ± 11 min | 30 / 0 / 0 |
| CP-SAT rolling − Nearest nest | +2.5 ± 0.8 pts | +0.3 ± 0.7 pts | +5.4 ± 1.6 pts | −19 ± 11 min | 25 / 2 / 3 |

This README reports a few dozen such intervals, so a 95% interval that only
just clears zero should be read as suggestive, not settled. The headline
differences above clear it by a wide margin.

![policy comparison](docs/figures/policy_comparison.png)

**Protection levels.** Same 30 days, each row against the same policy
without protection:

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

**Safety margin.** Plans never go below the 20% landing reserve, but the
simulator flies the *actual* wind, which can be stronger than the forecast
plus the 2 m/s planning margin. Over 30 days that happened on 1 or 2 of the
6,073-7,108 sorties each policy flew, lowest landing charge 19.1% (FIFO).
Counts that small can't rank the policies; what keeps them rare is the
margin, which the wind sweep under Sensitivity tests.

**What do disruptions cost, and would a demand forecast help?** I re-ran the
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

![clean days](docs/figures/clean_days.png)

## Sensitivity

One parameter at a time, everything else at the base case, the same 6 days at
every point (`make sensitivity`). Six days is enough to rank big effects and
too few for small ones, so the numbers below are paired differences on matched
days (mean ± 95% t-interval, priority-weighted service).

![sensitivity](docs/figures/sensitivity.png)

* **Chargers are the fragile resource.** One charger fewer per nest costs
  4.7-7.4 pts for every policy, one drone fewer 1.9-4.5 pts, one pack fewer
  1.7-3.6 pts. One more of any resource gains at most 1.3 pts, so the base
  fleet sits near the knee, and a charger is the unit whose loss hurts most.
* **A higher battery reserve is close to free.** Moving the landing reserve
  anywhere from 15% to 30% changes no policy by more than 1.4 pts, and none
  of those changes is distinguishable from zero on six days.
* **Wind is absorbed until it isn't.** At 1.5x the mean wind every policy
  loses about 2 pts. At 2x, four of the six days barely change, but on the
  other two weighted service falls 6-20 pts for every policy: planning with
  forecast plus margin, fewer sorties fit within range (CP-SAT flies 44 fewer
  on day 2), and the margin no longer covers forecast error (2-3 landings
  below the reserve per policy, none at 1x or 1.5x).
* **Under overload the simple rule wins.** On these six days CP-SAT leads
  the nearest-nest rule by 1.5 ± 2.0 pts at base demand (more than its
  30-day lead of 0.3, so the sample flatters it). At 1.2x demand the two tie
  (−0.4 ± 2.9 pts); at 1.4x the nearest-nest rule is ahead by 4.4 ± 1.6 pts
  and wins all six days. That is at a 0.5 s deterministic budget per
  re-plan, while CP-SAT's wall time per re-plan grows from 0.9 s to 2.3 s.
  Is that the solver budget? Re-running the 1.4x days with 4x the budget
  (`make overload`; 7.9 s of wall time per re-plan) recovers 1.5 ± 1.2 pts,
  but CP-SAT still trails the rule by 2.9 ± 1.1 pts and loses all six days,
  with the same STAT on-time and less ROUTINE on time. So the budget explains
  about a third of the gap; I haven't isolated the rest. In operations I
  would switch to the nearest-nest rule when the open queue passes what the
  planner was tested on.

## Real-flight checks (CMU ALFA)

The scenario is synthetic. To test two of its physical assumptions against
real flights I used CMU's ALFA dataset (`make alfa-data alfa`): 47 autonomous
flight sequences of a Carbon-Z T-28 fixed-wing UAV (Pittsburgh, 2018), with
engine, aileron, rudder and elevator faults injected mid-flight. What it can
and cannot check:

* The battery topic is zero in every processed sequence, so ALFA says
  **nothing about power or energy**. Only kinematics are used.
* Sequences last 26–233 s, much shorter than a 10–35 min sortie, and the
  aircraft flies at 16 m/s, not 25 m/s.
* Faults were injected on purpose, so ALFA gives **no failure rates**.

![ALFA checks](docs/figures/alfa_checks.png)

**1. Ground speed vs plan (left).** For each 10-s window of steady,
autonomous flight before any fault (123 windows, 39 flights), I compared the
planner's ground-speed prediction with GPS. The prediction uses
`energy.ground_speed_ms`, the commanded airspeed and the wind estimated in the
first 10 s of the flight. The median error is 0.3 m/s *faster* than planned.
The 95th percentile is 2.6 m/s slower than planned (95% CI 1.4–3.4 m/s,
resampling whole flights). Even with the wind measured during the window, the
95th percentile is 1.8 m/s, because airspeed does not hold the command
exactly. **8% of windows (3–14%) were more than 2 m/s slower than
planned**, i.e. beyond what the planner's wind margin absorbs on a headwind
leg. That fits the simulator's own count: 0–9 landings below the reserve
per policy over 30 days (~6,000–7,000 sorties).

**2. Wind change within a flight (middle).** The estimated wind vector
changes by a median 0.5 m/s over 30 s and 0.8 m/s over 60 s (median over
flights of each flight's 95th percentile: 0.8 and 1.05 m/s). But in 9 of 36
flights its 95th percentile change over 60 s exceeded 2 m/s, up to 8.5 m/s in
one flight. ALFA cannot tell gusts from estimator transients. Either way,
holding the takeoff wind for a 35-minute sortie (a limitation listed below)
understates the spread.

**3. Engine cut (right).** In the 23 engine-failure flights the aircraft
glided a median 7.4 m per metre of height lost (range 4.1–18.9, sinking
1.9 m/s, observed for a median 15 s until the sequence ends). From 120 m
above ground that is about 0.9 km. The benchmark treats every abort as "fly
back to the nest, inspect for 1–2 h". A propulsion loss farther than about
0.9 km from the nest instead puts the aircraft down off-site. With sites up
to 36 km away, that was 90–92% of propulsion-loss aborts in the sweep below.

**What that does to the service.** The simulator now has an opt-in
propulsion-loss model (`disruptions.abort_engine_frac`, off by default, so
every number above is unchanged; the 0-share rows below reproduce
`results/benchmark.csv` exactly). A propulsion loss happens where the
aircraft would have turned back. Beyond glide range, the drone and its pack
are out for the rest of the day and the request is re-queued. ALFA cannot
say what share of aborts are propulsion losses, so the table sweeps it over
the 30 benchmark days (`make engine-out`; paired differences in
weighted service vs the same days with no propulsion losses, mean ± 95%
t-interval):

| Abort rate | Propulsion-loss share | Aircraft lost / day (of 12) | Priority | Nearest nest | CP-SAT rolling |
|---|---|---|---|---|---|
| 1.5% (base) | 50% | 1.5–1.6 | −1.3 ± 0.9 pts | −1.3 ± 0.6 pts | −1.0 ± 0.5 pts |
| 1.5% (base) | 100% | 2.6–2.9 | −2.2 ± 1.1 pts | −2.9 ± 1.1 pts | −2.0 ± 0.8 pts |
| 4.5% | 100% | 6.6–7.0 | −9.5 ± 2.3 pts | −12.9 ± 2.8 pts | −11.0 ± 2.0 pts |

At the base abort rate, losing aircraft costs at most a few points. Losing a
drone and a pack is far worse than a 1–2 h inspection, but it happens only
one to three times a day. At three times the abort rate it dominates every
other disruption in the model. The nearest-nest rule loses the most, and
CP-SAT's lead over it grows with the losses: +0.3 ± 0.7 pts with none,
+0.7 ± 0.8 at a 50% share, +1.3 ± 0.7 at 100% (CP-SAT ahead on 23 of 30
days) and +2.4 ± 2.0 at 4.5% (19 of 30). With aircraft scarce, re-planning
which nest serves which request starts to pay. The last two intervals clear
zero, but they are two of many comparisons in this README, so read them as a
direction rather than a proven gap. The ranking of policies does not change.
The operational lessons are about the aircraft: spare airframes and packs at
each nest, and a recovery process for off-site landings.

**Wind that changes during the sortie.** The benchmark flies each sortie in
the wind of its takeoff hour. A second opt-in model
(`disruptions.wind_shift_quantiles_ms`, off by default) changes the wind at
the drop point by a vector of random direction, sized from ALFA's
distribution of 90-s wind changes (flight-weighted: median 0.9 m/s, 24% above
2 m/s, 99th percentile 8.9 m/s). The return leg flies in the new wind, and
an aircraft that cannot get home in it (no headway, or the pack runs flat)
makes a forced landing after delivering and is out for the day. A sortie is
about 11 min out, far longer than ALFA's 90 s, so 1x ALFA is a lower bound
and 2x and 3x are stress cases (`make wind-shift`; same 30 days, the 0x rows
reproduce `results/benchmark.csv` exactly):

| Wind change | Landings below the 20% reserve (30 days, CP-SAT / nearest / Priority) | Forced landings (30 days, same order) | Weighted service vs no change, CP-SAT | Nearest nest | Priority |
|---|---|---|---|---|---|
| none (benchmark) | 2 / 1 / 1 | 0 / 0 / 0 | — | — | — |
| 1x ALFA 90 s | 17 / 7 / 27 | 0 / 1 / 0 | −0.2 ± 0.6 pts | +0.1 ± 0.3 pts | +0.3 ± 0.6 pts |
| 2x | 48 / 21 / 87 | 14 / 8 / 19 | −0.5 ± 0.9 pts | −0.3 ± 0.5 pts | −0.6 ± 1.0 pts |
| 3x | 140 / 100 / 185 | 83 / 76 / 90 | −3.2 ± 1.5 pts | −2.8 ± 1.0 pts | −3.5 ± 1.1 pts |

At ALFA's own size the service does not move, but landings below the reserve
go from one or two in 30 days to 7–27 (2.4 per 1,000 sorties for CP-SAT).
The 2 m/s planning margin protects the delivery, not the reserve. At twice
ALFA's size aircraft start to come down short of the nest; at three times,
about 2.5–3 a day, and the service drops about 3 pts. The nearest-nest rule
has the fewest reserve breaches and forced landings because its sorties are
shortest; Priority, which flies farthest, has the most. CP-SAT and the
nearest-nest rule stay level in every row (gaps of 0.1 pts or less, all
intervals across zero), so wind changes are a reason to fly shorter sorties,
not a reason to pick one of those two policies over the other.

![disruption sweeps](docs/figures/disruption_sweeps.png)

## The scenario

![network](docs/figures/network_map.png)

* **Network.** Three nests at real town centers (Round Rock, downtown Austin,
  Buda) serving 32 hospitals, clinics, urgent cares and labs. Sites are
  synthetic, generated from a fixed seed, and every site is within 36 km of at
  least one nest.
* **Demand.** Non-homogeneous Poisson arrivals with morning and afternoon peaks.
  The priority mix depends on the site (hospitals order STAT blood, labs never do).
  Demand, weather and charger faults draw from separate random streams, and
  higher demand levels are built by adding requests to the same day (Poisson
  thinning), so a 1.4x day contains every request of the 1.0x day under the
  same weather.

  | Class | SLA | Weight | Payload |
  |---|---|---|---|
  | STAT | 30 min | 10 | 1.2-2.2 kg |
  | URGENT | 60 min | 4 | 0.5-1.5 kg |
  | ROUTINE | 180 min | 1 | 0.3-2.0 kg |
* **Operations.** Battery-swap model: a drone lands, swaps to a charged pack and
  is ready 4 minutes later; the used pack goes onto a charger. So each nest has
  **three** resources: drones, packs and chargers. A pack cycle (flight +
  recharge, about 50 min) is far longer than a drone cycle (about 30 min), so
  the battery pool, not the airframes, is usually the bottleneck.
* **Aircraft.** Fixed-wing VTOL, 90 km/h cruise, 800 Wh pack, 20% landing
  reserve, ~40 km still-air radius with 2 kg. Energy is power × time per flight
  phase, with ground speed from the wind triangle. Any wind increases the
  energy of an out-and-back trip, because the time lost into the wind exceeds
  the time gained with it: 1/(v−w) + 1/(v+w) > 2/v.
* **Disruptions.** Hourly wind (Weibull daily mean, AR(1) hourly) with forecast
  error; 25% of days have a 30-90 min afternoon storm hold; 1.5% of sorties
  abort and return (drone grounded 1-2 h for inspection, request re-queued if
  it can still be saved); 15% chance per nest per day that a charger fails for
  1.5-4 h.

## The optimization model

Full formulation: **[docs/model.md](docs/model.md)**. In short:

* One option per feasible (request, nest, forecast hour of takeoff), each
  with that hour's durations and energy, at most one chosen per request.
  Options that would land below the 20% reserve or miss the SLA are never
  created.
* Each chosen option occupies three optional intervals: **drone**
  [takeoff, landing + turnaround), **charger** [charge start, + recharge time),
  and **pack** [takeoff, end of recharge). The recharge may wait for a free
  charger, and the pack stays busy while it waits.
* `AddCumulative` per resource per nest. Units are identical and every sortie
  returns home, so this is exact rather than a relaxation: interval graphs are
  perfect, so "≤ k overlapping" ⇔ "assignable to k machines".
* Objective: priority-weighted value of serving minus weighted waiting time,
  with a serving bonus larger than any SLA so the objective is lexicographic in
  one solve. Deadlines are hard.
* Re-solved every 10 min and on every STAT/URGENT arrival or disruption, with
  the previous plan as a warm start. Only sorties whose takeoff time has come
  are executed. A sortie in the air is planned around as it was planned at
  takeoff; the planner learns its real landing time, energy and any abort
  when it lands, and reserves the charger time its pack will need.
* Each solve gets a fixed CP-SAT *deterministic* time budget instead of a
  wall-clock limit, so every number in this README reproduces exactly (a test
  replays a CP-SAT day and checks every sortie). On the benchmark a re-plan
  takes 0.8 s of wall time on one core on average (worst day 2.1 s), about
  140 re-plans a day.
* If a re-plan ever finds no solution, the dispatcher keeps flying its last
  plan and the day's KPIs count the event. It never happened in any run here,
  and no re-plan ever reached the wall-clock safety cap; a test forces the
  failure path.

## Assumptions and limitations

* Sites, demand rates and aircraft numbers are synthetic, order-of-magnitude
  estimates, not any operator's data. A real site list, demand log or aircraft
  spec drops into `configs/`.
* Every sortie is a single out-and-back delivery from a nest; no multi-drop
  routing, no inventory limit on blood products at the nest, no repositioning
  of drones or packs between nests.
* No pick/pack time at the nest and no limit on how many aircraft one remote
  pilot supervises; both would add a fourth resource to the same model.
* Packs are always recharged to full; no partial-charge dispatching, battery
  degradation or charge taper.
* No gust limit, airspace deconfliction, noise or overflight restrictions, and
  no regulatory (Part 135 / BVLOS) constraints beyond the daylight window and
  the landing reserve.
* Storm holds, aborts and charger faults are never forecast; the planner learns
  of them when they happen.
* The benchmark keeps the takeoff-hour wind for the whole sortie (10-35 min),
  and a faulty charger finishes the pack already on it before going down.
  The opt-in wind-change model and `make wind-shift` measure the first, with
  one change per sortie at the drop point; ALFA only covers changes over
  90 s, so the size of a change over a whole outbound leg is a sweep, not a
  measurement.
* In the benchmark every abort flies home. ALFA's engine-out glide (~0.9 km
  from 120 m) says propulsion faults would not. The opt-in propulsion-loss
  model and `make engine-out` measure the effect, but the share of aborts
  that are propulsion losses is unknown.
* ALFA is a 2018 dataset from one small fixed-wing aircraft in one city. It
  checks kinematics and glide, not this aircraft's energy model.
* The two slack parameters (nearest-nest rule waits until 5 min before its
  latest takeoff, greedy protection gives way 15 min before) were set once and
  not tuned.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
make install                            # pinned versions (requirements-dev.txt)

make test                               # 62 tests, ~3 min
make quick                              # 3-day benchmark, ~3 min, results/quick.csv
make alfa-data alfa                     # CMU ALFA: 272 MB download (MD5-checked), checks + figure, ~1 min
make engine-out                         # propulsion-loss sweep, 30 days, ~2 h on 4 cores
make wind-shift                         # in-flight wind-change sweep, 30 days, ~70 min on 4 cores
make dashboard-cache                    # precompute the dashboard's default day (a few minutes; not committed)
streamlit run app/streamlit_app.py      # dashboard; without the cache the first view is simulated live (1-3 min)
make results                            # every experiment and figure (~6 h on 4 cores; resumes if interrupted)
```

The dashboard lets you pick a day, change demand, wind and the fleet at each
nest, and compare policies on a map of the flights, a per-drone schedule with
the charged-pack inventory, a single dispatch decision (which nest each policy
chose for one request and why it mattered), and an ops log of storms, aborts
and faults.

## Repository layout

```
configs/austin_medical.yaml   network, demand, weather and disruption parameters
src/dronedispatch/
  energy.py        flight time and battery energy under wind
  scenario.py      nests, sites, demand and weather generation
  optimizer.py     CP-SAT model, warm starts, unit assignment
  simulation.py    discrete-event simulator (the physical truth)
  policies.py      FIFO, Priority, nearest-nest rule, rolling CP-SAT (+ look-ahead variant)
  metrics.py       KPIs
  experiments.py   Monte Carlo runner, sensitivity grid, paired t-intervals
  alfa.py          CMU ALFA loader and real-flight checks (ground speed, wind drift, engine-out glide)
scripts/           benchmark, clean days, sensitivity, overload, ALFA download/checks, engine-out and wind-change sweeps, figures, dashboard cache
results/           every CSV the README numbers come from (results/.runs caches single runs, git-ignored)
app/               Streamlit dashboard (make dashboard-cache writes its default view to app/cache, git-ignored)
tests/             model, simulator, invariant and reproducibility tests
```

## Data credits

Real-flight checks use the ALFA dataset (data DOI
[10.1184/R1/12707963.v1](https://doi.org/10.1184/R1/12707963.v1); figshare
lists CC BY 4.0, the dataset README says CC0, and this repository follows
the stricter CC BY 4.0). `make alfa-data` downloads it; only derived
statistics (`results/alfa_*.csv`) are committed.

> Keipour, A., Mousaei, M., & Scherer, S. (2021). ALFA: A dataset for UAV
> fault and anomaly detection. *The International Journal of Robotics
> Research*, 40(2-3), 515-520.

## Licence

Code: MIT ([LICENSE](LICENSE)). Data credits as above.
