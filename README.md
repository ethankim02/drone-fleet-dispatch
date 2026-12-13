# Medical drone fleet dispatch & charging optimization

A rolling-horizon **CP-SAT** dispatcher for a hub-and-spoke medical drone network,
stress-tested in a **discrete-event simulator** with storms, in-flight aborts,
charger faults and wind forecast error, and benchmarked against the dispatch
rules an operations team would actually run.

The question is the one a mission-ops lead asks all day: *a STAT blood order
just came in, three nests have different numbers of drones, charged packs and
free chargers. Which nest flies it, when, and what does that do to everything
else in the queue?*

**In short.** Over 30 simulated days, rolling CP-SAT delivers 97.0% of
requests on time against 83.8% for a "STAT first" dispatch rule (better on 29
of 30 days). Most of that gain is one rule the optimizer revealed: *fly from
the nearest nest unless waiting would miss the deadline*, which ties CP-SAT on
priority-weighted service (95.0% vs 95.3%). The optimizer still wins on
ROUTINE throughput and when one nest loses aircraft mid-day. It falls behind
when every nest starts short of capacity, significantly only at 1.4x demand,
where the one-line rule wins all six test days.

![On-time delivery by dispatch policy over 30 simulated days](docs/figures/policy_comparison.png)

## What I found

1. **The greedy "STAT first" rule loses because of where it flies from, not
   what it flies first.** It launches from whichever nest has a drone and a
   charged pack *right now*, so 48% of its sorties come from a farther nest,
   each one 13 km longer each way. Longer flights keep packs off the shelf
   longer (flight + recharge), which starves the next request. ROUTINE
   on-time falls to 71%.
2. **The optimizer found the fix, and most of the fix is one rule.** CP-SAT
   rolling beats the Priority rule on 29 of 30 days and ties the other
   (+13.2 pts on time, +5.1 pts weighted service). Adding the nearest-nest
   line to the Priority rule gets the same weighted service (+0.3 ± 0.7 pts
   in CP-SAT's favour; ahead on 17 days, behind on 12) with 6.1 pts less
   drone utilization.
3. **What the optimizer still adds is ROUTINE throughput, not priority.** On
   STAT it is no better than the rule (92.0% vs 93.1%, −1.1 ± 1.2 pts). Its
   extra +2.5 ± 0.8 pts of on-time deliveries (better on 25 of 30 days) are
   almost all ROUTINE (+5.4 pts). They come from planning all three nests at
   once: 17% of its sorties fly from a farther nest (7.5 km extra) where the
   plan has the nearer nest's drones or packs booked, a trade a fixed rule
   cannot weigh.
4. **Whether the optimizer helps depends on spare capacity.** At 1.4x demand
   the nearest-nest rule wins all six test days by 4.4 ± 1.6 pts, and 4x the
   solver budget closes only a third of that gap. One drone or one charger
   fewer per nest pushes the same way (not significant on six days). Losing
   aircraft mid-day is the reverse: one nest is short while the others are
   not, and CP-SAT's lead grows to +1.3 ± 0.7 pts. So I would gate the
   optimizer on fleet-wide spare capacity and fall back to the rule
   ([details](docs/results.md#sensitivity)).
5. **Holding capacity back for STAT orders is a trade, not a free win.**
   Reserving a nest's last drone or pack for STAT buys +1.9 pts of STAT on
   time and costs 9.4 pts of ROUTINE, which cancel at a 10:1 weight
   ([details](docs/results.md#protection-levels)).
6. **Real flights (CMU ALFA) support the planning margin, but not the abort
   model.** In 39 real autonomous flights, 8% of 10-second windows flew more
   than 2 m/s slower than planned, so the 2 m/s wind margin covers most, not
   all, single legs. After an engine cut the aircraft glided about 0.9 km
   from 120 m, so "every abort flies home" is optimistic: if every abort were
   a propulsion loss, CP-SAT would lose 2.0 ± 0.8 pts of weighted service.
   A mid-sortie wind change of ALFA's size leaves the service unchanged but
   multiplies landings below the reserve
   ([details](docs/validation.md)).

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

This project reports a few dozen such intervals, so a 95% interval that only
just clears zero should be read as suggestive, not settled. The headline
differences above clear it by a wide margin.

## More results

* [Protection levels, safety margin, cost of disruptions, value of a demand
  forecast, sensitivity](docs/results.md)
* [Real-flight checks against CMU ALFA, propulsion-loss and wind-change
  sweeps](docs/validation.md)
* [Full optimization model and statistics](docs/model.md)

## The scenario

![network](docs/figures/network_map.png)

* **Network.** Three nests at real town centers (Round Rock, downtown Austin,
  Buda) serving 32 synthetic hospitals, clinics, urgent cares and labs, all
  within 36 km of a nest.
* **Demand.** Non-homogeneous Poisson arrivals with morning and afternoon
  peaks; the priority mix depends on the site (hospitals order STAT blood,
  labs never do). Demand, weather and faults have separate random streams,
  and higher demand is built by adding requests to the same day, so a 1.4x
  day contains every request of the 1.0x day.

  | Class | SLA | Weight | Payload |
  |---|---|---|---|
  | STAT | 30 min | 10 | 1.2-2.2 kg |
  | URGENT | 60 min | 4 | 0.5-1.5 kg |
  | ROUTINE | 180 min | 1 | 0.3-2.0 kg |
* **Operations.** A drone lands, swaps to a charged pack and is ready 4
  minutes later; the used pack goes onto a charger. So each nest has three
  resources: drones, packs and chargers. A pack cycle (about 50 min) is far
  longer than a drone cycle (about 30 min), so packs, not airframes, are
  usually the bottleneck.
* **Aircraft.** Fixed-wing VTOL, 90 km/h cruise, 800 Wh pack, 20% landing
  reserve, ~40 km still-air radius with 2 kg. Energy is power × time per
  phase, with ground speed from the wind triangle.
* **Disruptions.** Hourly wind with forecast error; 25% of days have a
  30-90 min afternoon storm hold; 1.5% of sorties abort and return (drone
  grounded 1-2 h); 15% chance per nest per day of a charger down for 1.5-4 h.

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
  are executed; the planner learns a sortie's real landing time, energy and
  any abort when it lands.
* Each solve gets a fixed CP-SAT *deterministic* time budget instead of a
  wall-clock limit, so every number in this README reproduces exactly apart
  from solver wall time (a test replays a CP-SAT day and checks every
  sortie). About 140 re-plans a day; no re-plan in any run here failed or
  reached the wall-clock safety cap.

## Running it in operations

How I would deploy it, not something tested here:

* **Latency.** A re-plan takes 0.8 s on one core on average (worst day
  2.1 s) on a 10-minute cycle plus event triggers, under a deterministic
  budget and a wall-clock cap, so it fits a dispatcher's loop with room to
  spare.
* **Fallbacks.** If a re-plan finds no solution, the dispatcher keeps flying
  its last plan (a test forces this path). When fleet-wide spare capacity
  drops below what the planner was tested on, dispatch switches to the
  nearest-nest rule.
* **Monitoring.** Solver time and wall-cap hits, share of farther-nest
  sorties, open queue against charged packs and free drones, landings below
  the reserve and forced landings, each with an alert threshold.
* **Rollout.** Run the optimizer in shadow mode next to the current rule,
  compare the plans on the same days, then switch one nest at a time.

## Assumptions and limitations

* Sites, demand rates and aircraft numbers are synthetic, order-of-magnitude
  estimates, not any operator's data; a real site list, demand log or
  aircraft spec drops into `configs/`.
* Every sortie is a single out-and-back delivery; no multi-drop routing,
  blood inventory at the nest, repositioning between nests, pick/pack time
  or pilot-to-aircraft ratio.
* Packs always recharge to full; no battery degradation or charge taper.
* No gust limit, airspace deconfliction, noise rules or Part 135 / BVLOS
  constraints beyond the daylight window and the landing reserve.
* Storms, aborts and charger faults are never forecast. The benchmark keeps
  the takeoff-hour wind for the whole sortie and flies every abort home;
  opt-in models test both ([validation](docs/validation.md)), but the share
  of aborts that are propulsion losses is unknown.
* ALFA is a 2018 dataset from one small fixed-wing aircraft. It checks
  kinematics and glide, not this aircraft's energy model.
* The two slack parameters of the rule-based policies were set once and not
  tuned.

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
docs/              model formulation, further results, real-flight validation, figures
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
