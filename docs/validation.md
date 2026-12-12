# Real-flight checks (CMU ALFA)

[Back to the README](../README.md)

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

![ALFA checks](figures/alfa_checks.png)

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
leg. A single slow 10-s window rarely sinks a sortie, because the energy
budget is spent over a 10-35 min round trip in which slow and fast stretches largely
average out, and the simulator agrees: 1–2 landings below the reserve per
policy over 30 days (6,073–7,108 sorties).

**2. Wind change within a flight (middle).** The estimated wind vector
changes by a median 0.5 m/s over 30 s and 0.8 m/s over 60 s (median over
flights of each flight's 95th percentile: 0.8 and 1.05 m/s). But in 9 of 36
flights its 95th percentile change over 60 s exceeded 2 m/s, up to 8.5 m/s in
one flight. ALFA cannot tell gusts from estimator transients. Either way,
holding the takeoff wind for a 35-minute sortie (a
[limitation](../README.md#assumptions-and-limitations) of the benchmark)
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
every README number is unchanged; the 0-share rows below reproduce every
KPI in `results/benchmark.csv`, all but solver wall time). A propulsion loss happens where the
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
other disruption in the model. At a 100% share the nearest-nest rule loses
the most (at 50% it ties Priority), and
CP-SAT's lead over it grows with the losses: +0.3 ± 0.7 pts with none,
+0.7 ± 0.8 at a 50% share and +1.3 ± 0.7 at 100% (CP-SAT ahead on 23 of
30 days). At a 4.5% abort rate the lead is +0.6 ± 0.7 with no losses and
+2.4 ± 2.0 when every abort is one (ahead on 19 of 30). A loss leaves one
nest short while the others are not, and re-planning which nest serves which
request starts to pay. Starting the day with fewer aircraft at every nest
has the opposite effect ([sensitivity](results.md#sensitivity)). The +1.3
and +2.4 intervals clear zero, but they are two of many comparisons in this
project, so read them as a direction rather than a proven gap. The ranking of policies does not change.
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
reproduce every KPI in `results/benchmark.csv` but solver wall time):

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
nearest-nest rule stay level in every wind-change row (gaps of 0.15 pts or less, all
intervals across zero), so wind changes are a reason to fly shorter sorties,
not a reason to pick one of those two policies over the other.

![disruption sweeps](figures/disruption_sweeps.png)
