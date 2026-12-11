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
   charged pack *right now*, so 47% of its sorties come from a farther nest,
   each one 13 km longer each way than flying from the nearest nest. Longer
   flights keep packs off the shelf longer (flight + recharge), which starves
   the next request. ROUTINE on-time falls to 73%.
2. **The optimizer found the fix, and most of the fix is one rule.** CP-SAT
   rolling beats the Priority rule on all 30 days (+11.4 pts on-time, +4.7
   pts weighted service). Adding one line to the Priority rule, *fly from the
   nearest nest unless waiting would miss the deadline*, gets the same
   weighted service (95.9% vs 96.1%, difference +0.2 ± 0.6 pts, 14 days each
   way) with 5.9 pts less drone utilization and no landings below the
   battery reserve.
3. **What the optimizer still adds** is +1.9 pts of on-time deliveries
   (+4.2 pts on ROUTINE, better on 22 of 30 days) by coordinating across
   nests. That is the case for running it: as the planner, and as the tool
   that tells you which simple rule to deploy where it can't run.
4. **Holding capacity back for STAT orders is a trade, not a free win.** A
   protection level (ROUTINE may not take a nest's last drone or pack) buys
   +1.4 pts of STAT on-time and costs 7.7 pts of ROUTINE. At a 10:1 weight
   the two cancel (weighted service −0.1 ± 0.5 pts); protecting two units
   costs 29 pts of ROUTINE for +1.9 pts of STAT. Worth it only if a late
   STAT is valued at well over ten late ROUTINE orders.

![schedule](docs/figures/schedule_example.png)

*Day 17 of the benchmark, picked automatically because its gap between the
two policies is the median of the 30 days. Same requests, same aborts: the
Priority rule leaves 30 of 233 requests late or missed, the optimizer 1. Day 17
had no storm; storm days are in the dashboard.*

## Results

30 simulated operating days (08:00-20:00, ~240 requests/day, 12 drones,
3 nests). Every policy sees the **same** demand, weather, charger faults and
in-flight aborts (common random numbers, keyed by request and attempt).

| Policy | On time, all | STAT (30 min SLA) | ROUTINE (180 min) | Priority-weighted service | p95 request→delivery (delivered, incl. late) | Drone utilization | Landings below 20% reserve (30 days) |
|---|---|---|---|---|---|---|---|
| FIFO | 83.4% | 38.7% | 99.1% | 64.3% | 65 min | 69% | 9 |
| Priority (STAT first, then earliest deadline) | 85.3% | 91.1% | 73.2% | 91.5% | 159 min | 70% | 5 |
| **Priority + nearest nest** (one-line rule) | 94.8% | 95.0% | 91.9% | 95.9% | 113 min | 57% | 0 |
| **CP-SAT rolling** | 96.7% | 94.2% | 96.1% | 96.1% | 102 min | 62% | 1 |

FIFO's short p95 is not a win: it lets 61% of STAT orders expire undelivered,
and undelivered orders have no delivery time. Misses are in the on-time columns.

Paired differences over the same 30 days (mean ± 95% t-interval; the last
column counts days on the *on-time* metric):

| Comparison | On time, all | Weighted service | ROUTINE on time | p95 wait | Days better / equal / worse (on time) |
|---|---|---|---|---|---|
| CP-SAT rolling − Priority | +11.4 ± 1.6 pts | +4.7 ± 0.8 pts | +22.9 ± 3.6 pts | −57 ± 16 min | 30 / 0 / 0 |
| Nearest nest − Priority | +9.5 ± 1.7 pts | +4.5 ± 0.8 pts | +18.7 ± 3.8 pts | −46 ± 12 min | 29 / 1 / 0 |
| CP-SAT rolling − Nearest nest | +1.9 ± 1.1 pts | +0.2 ± 0.6 pts | +4.2 ± 2.3 pts | −11 ± 13 min | 22 / 3 / 5 |

![policy comparison](docs/figures/policy_comparison.png)

**Protection levels.** Same 30 days, each row against the same policy
without protection:

| Change | STAT on time | URGENT on time | ROUTINE on time | Weighted service | p95 wait |
|---|---|---|---|---|---|
| CP-SAT rolling, protect 1 unit | +1.4 ± 1.2 pts | +0.3 ± 0.4 pts | −7.7 ± 2.4 pts | −0.1 ± 0.5 pts | +24 ± 8 min |
| CP-SAT rolling, protect 2 units | +1.9 ± 1.1 pts | +0.5 ± 0.4 pts | −29.2 ± 3.1 pts | −2.5 ± 0.6 pts | +60 ± 18 min |
| Priority rule, protect 1 unit | +2.0 ± 1.2 pts | +0.9 ± 0.5 pts | −8.4 ± 2.0 pts | +0.3 ± 0.5 pts | +12 ± 5 min |

A reserved unit only helps when a STAT order arrives at a nest with nothing
left *and* no other nest can reach the site in time. With three overlapping
nests that is rare, so the reserved unit mostly sits idle while ROUTINE orders
wait. A sparser network, or a STAT weight well above 10, would change the
answer.

**Safety margin.** Plans never go below the 20% landing reserve, but the
simulator flies the *actual* wind, which can be stronger than the forecast
plus the 2 m/s planning margin. Over 30 days that happened on 0-9 of the
6,000-7,000 sorties each policy flew, lowest landing charge 18.1% (FIFO).
Shorter flights are the best protection: the two policies that fly from the
nearest nest had 0 and 1.

**How much is left on the table?** On days without storms, aborts, charger
faults or forecast error (10 days, every policy planning with the true wind),
rolling CP-SAT delivers 98.8% on time and 98.9% weighted service, the
nearest-nest rule 97.1% and 98.4%, the Priority rule 88.5% and 94.0%. On a
clean day there is at most about 1 pt left for any policy to win, so
disruptions, and the planning margin they force, cost about 3 pts of
weighted service. On one of the ten days CP-SAT also proved that no plan in
the model can beat 98.7% weighted service, and rolling CP-SAT reached it.

I also tried a whole-day "hindsight" model that knows every request at 08:00.
It does *worse* than re-planning every 10 minutes (92.3% weighted service,
stopping 1-20% short of its own bound after 60 s). The reason is rounding:
the model rounds every duration up to whole minutes, so the schedule the
real-time policy actually flew is not feasible in it (checked by fixing CP-SAT
to that schedule). On one test day the rounded schedule needs 8 battery packs
at a nest that has 7. The whole-day model has to start from scratch on about
1,400 options, and within a minute it cannot find a comparable plan. Solving
small problems as information arrives is what keeps this tractable, so I use
the clean-day results above as the yardstick instead of the hindsight plan.

![clean days](docs/figures/clean_days.png)

## The scenario

![network](docs/figures/network_map.png)

* **Network.** Three nests at real town centers (Round Rock, downtown Austin,
  Buda) serving 32 hospitals, clinics, urgent cares and labs. Sites are
  synthetic, generated from a fixed seed, and every site is within 36 km of at
  least one nest.
* **Demand.** Non-homogeneous Poisson arrivals with morning and afternoon peaks.
  The priority mix depends on the site (hospitals order STAT blood, labs never do).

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
  wall-clock limit, so every number in this README reproduces exactly.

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
* The simulator keeps the takeoff-hour wind for the whole sortie (10-35 min),
  and a faulty charger finishes the pack already on it before going down.
* The two slack parameters (nearest-nest rule waits until 5 min before its
  latest takeoff, greedy protection gives way 15 min before) were set once and
  not tuned.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
make install                            # pinned versions (requirements-dev.txt)

make test                               # 44 tests, ~3 min
make quick                              # 3-day benchmark, ~3 min, results/quick.csv
streamlit run app/streamlit_app.py      # dashboard; the default day is precomputed
make results                            # every experiment and figure (~3 h on 4 cores)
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
  optimizer.py     CP-SAT model, warm starts, bounds, unit assignment
  simulation.py    discrete-event simulator (the physical truth)
  policies.py      FIFO, Priority, nearest-nest rule, rolling CP-SAT, plan replay
  metrics.py       KPIs
  experiments.py   Monte Carlo runner, hindsight plan, paired CIs
scripts/           benchmark, hindsight, sensitivity, figures, dashboard cache
results/           every CSV the README numbers come from
app/               Streamlit dashboard (+ precomputed default view in app/cache)
tests/             model, simulator, invariant and reproducibility tests
```
