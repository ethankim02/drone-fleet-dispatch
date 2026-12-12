# Model formulation

## Sets and data

| Symbol | Meaning |
|---|---|
| $R$ | open delivery requests; request $r$ has release $a_r$, deadline $d_r = a_r + \text{SLA}_r$, weight $w_r$, payload $m_r$ |
| $N$ | nests; nest $n$ has $D_n$ drones, $P_n$ battery packs, $C_n$ chargers |
| $O \subseteq R \times N \times H$ | options: $(r,n,h)$, a sortie for $r$ from nest $n$ taking off in forecast hour $h$; created only if it is energy-feasible and can still meet $d_r$ |
| $\tau_{rn}$ | sortie time, takeoff to back on the pad (min) |
| $\delta_{rn}$ | takeoff to package on the ground (min) |
| $\kappa_{rn}$ | recharge time for the energy the sortie uses: $E_{rn}/P_\text{chg} + \text{overhead}$ |
| $\theta$ | drone turnaround (battery swap, payload load, preflight) |
| $e_o, \ell_o$ | takeoff window of option $o$: the part of hour $h$ after $\max(a_r, \text{now})$ and no later than $d_r - \delta_o$ |

All durations are rounded **up** to whole minutes, so an integer plan is always
physically feasible.

## Energy feasibility (pre-processing, not a constraint)

$$
E_{rn} = \frac{(P_\text{cruise} + k\,m_r)\,t^\text{out}_{rn} + P_\text{cruise}\,t^\text{back}_{rn} + P_\text{hover}(2t_\text{vtol} + t_\text{drop})}{3600}
\quad\le\quad (1-\rho)\,B
$$

with ground speeds from the wind triangle, $v_g = \sqrt{v_a^2 - w_\perp^2} + w_\parallel$,
using the forecast wind plus a planning margin. $\rho$ is the landing reserve (20%).
Options that violate this are never generated, which keeps the CP model small.

The forecast changes by the hour, and the solver chooses the takeoff minute.
So a request gets **one option per nest and per forecast hour** in which it
could take off, each with the durations, energy and recharge time of a sortie
planned with that hour's wind. The windows of a request's options are
disjoint and the solver picks at most one, so the plan matches the forecast
exactly instead of assuming the worst hour of a long window. (Reality can
still be worse than the forecast: the simulator flies the *actual* wind at
takeoff, and the 2 m/s planning margin exists for that gap. It also keeps the
takeoff-hour wind for the whole sortie; sorties last 10-35 minutes, so at most
one hour boundary is crossed.)

## Variables (per option $o = (r,n,h)$)

* $x_o \in \{0,1\}$: option chosen
* $s_o \in [e_o, \ell_o]$: takeoff minute
* $c_o \ge s_o + \tau_o$: recharge start (may wait for a free charger)
* optional intervals, present iff $x_o = 1$:
  * drone $[s_o,\ s_o + \tau_o + \theta)$
  * charger $[c_o,\ c_o + \kappa_o)$
  * pack $[s_o,\ c_o + \kappa_o)$ (variable length: a pack waiting for a charger is still unavailable)

## Constraints

$$\sum_{n,h} x_{rnh} \le 1 \qquad \forall r$$

$$\textsf{Cumulative}(\{\text{drone}_o : o \in O_n\} \cup F^D_n,\ D_n),\quad
\textsf{Cumulative}(\{\text{pack}_o\} \cup F^P_n,\ P_n),\quad
\textsf{Cumulative}(\{\text{charger}_o\} \cup F^C_n,\ C_n) \qquad \forall n$$

$F_n$ are fixed intervals for units already committed when re-planning (aircraft
in the air, packs on chargers, a drone in inspection, a faulty charger). Packs
still in the air will need a charger when they land, so the planner replays the
nest's first-come-first-served charging for them and reserves that charger time
too. Without it, a re-plan double-books chargers and the plan is optimistic
about when packs come back.

A sortie in the air is seen the way a dispatcher sees it: as planned at
takeoff (forecast wind plus margin, no abort). Its real landing time, energy
and whether it turns back only become known at the landing event, which
triggers a re-plan. A test flips the abort draw, landing time and energy of
every sortie in the air and checks that the committed intervals do not change.

**Why cumulative is exact here.** Drones (and packs, and chargers) at a nest are
identical and every sortie returns to its own nest. For unit-demand intervals,
"at most $k$ overlap at any instant" is equivalent to "the intervals can be
assigned to $k$ individual machines", because interval graphs are perfect
(chromatic number = clique number). So the model never has to choose tail
numbers; `assign_units` recovers them afterwards with a greedy colouring that is
optimal for interval graphs.

**Protection level (optional).** With protection $\pi$, ROUTINE sorties may
use at most $\max(0,\ L_n - |F^D_n(t)|)$ drones at any time $t$, where
$L_n = D_n - \pi$ and $|F^D_n(t)|$ is the number of drones still committed at
$t$ (same for packs). Every committed interval starts at the re-plan time, so
$|F^D_n(t)|$ only falls over time, and the constraint is one more cumulative
over the ROUTINE intervals plus the $L_n$ latest-ending committed ones, with
capacity $L_n$. It keeps $\pi$ units free for STAT/URGENT demand that has not
arrived yet: a booking limit, as in airline revenue management. The
constraint keeps binding when every unit is busy, which is when it matters
most; a test covers that case.

The greedy Priority+Protect rule applies the same idea at launch time: a
ROUTINE request may not take a nest's last $\pi$ free drones or ready packs
unless it is within 15 minutes of its latest feasible takeoff. The
nearest-nest rule waits for its nearest nest until 5 minutes before the latest
takeoff from there, then borrows the nest that delivers earliest. Neither
slack was tuned.

## Objective

$$
\max \sum_{o} w_r\big(M - (e_o - a_r) - \delta_o\big)\,x_o \;-\; \sum_o w_r\,(s_o - e_o)
$$

i.e. value of serving minus priority-weighted waiting time (request release to
delivery). $M = 1000$ minutes exceeds every SLA, so serving one more request of a
class always beats any amount of waiting: the objective is lexicographic
(throughput first, then speed) without a second solve. The delay term
$(s_o - e_o)$ is modelled with an auxiliary variable pinned to 0 when
$x_o = 0$; keeping every cost coefficient non-negative keeps the LP relaxation,
and therefore the reported gap, meaningful.

**Bound.** CP-SAT's own bound for cumulative scheduling is weak, so the code
also reports a capacity-free bound (every request served from its best nest at
its earliest takeoff) and uses the tighter of the two for the optimality gap.
Read that gap with care: the serving bonus $M$ makes up most of the objective,
so a small relative gap can hide a large gap on the waiting-time term.

There is no useful whole-day upper bound in the repo. The obvious one,
"every request that has any feasible option", is only a reachability check
(it equals 100% on nearly every day) and says nothing about capacity.
The clean-day experiment below measures the value of information directly
instead.

## Rolling horizon

In the simulator the model is re-solved every 10 minutes, immediately when a
STAT or URGENT request arrives, and after any disruption (abort, storm lifted,
charger fault, drone back from inspection). Only sorties whose takeoff time has
come are executed; everything else is re-planned with the newest information.
The previous plan is passed as a solution hint, which keeps consecutive plans
stable and makes CP-SAT start from a good incumbent. Each re-solve gets a
budget of 0.5 units of CP-SAT *deterministic* time rather than a wall-clock
limit (wall time per re-plan grows with the number of open requests; see the
README for measured values), so every run is reproducible
bit for bit on any machine (a wall-clock cap of 60x that budget only guards
against a badly overloaded machine; the KPIs count every re-plan it cuts
short as `solver_wall_cap_hits`; zero in every run reported here). If a
re-solve ever returns no solution, the dispatcher keeps executing its previous
plan for the requests that are still open and the day's KPIs count the event
(`solver_no_solution`; also zero in every run reported here).

**Value of a demand forecast.** `RollingCPSAT(lookahead_min=N)` is a thought
experiment, not a deployable policy: the planner also sees every request that
will arrive in the next N minutes, may plan its sortie, and launches it only
once the request exists. On disruption-free days, where every policy plans
with the true wind, the gap between N = 0 and N = 30 or 60 is what a perfect
short-term demand forecast would be worth.

The planner never reads the weather-hold schedule. Decisions are only taken
outside holds; when a hold lifts, that event triggers a fresh plan. A test
checks that the first plan of a day is identical with and without the storm.

## Statistics

Every policy runs on the same simulated days with common random numbers:
demand, weather, charger faults and each sortie's abort draw (keyed by request
and attempt) are identical across policies. Differences are reported as
paired means over days with a 95% Student-t interval ($n-1$ degrees of
freedom).

Demand, weather and charger faults draw from separate random streams
(`numpy.random.SeedSequence(seed).spawn(3)`), and every demand level is a
thinning of one candidate stream drawn at 2x the base rate (each candidate is
kept with probability `demand_scale / 2`). So the 1.0x day is a subset of the
1.2x and 1.4x days, under the same weather and faults, and the demand sweep
is paired the same way as the policy comparison. A test checks both.

The README reports a few dozen intervals without a multiple-comparison
correction; the headline differences clear zero by a wide margin, and
intervals that only just clear it are described as suggestive.
