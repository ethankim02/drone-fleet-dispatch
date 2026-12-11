# Model formulation

## Sets and data

| Symbol | Meaning |
|---|---|
| $R$ | open delivery requests; request $r$ has release $a_r$, deadline $d_r = a_r + \text{SLA}_r$, weight $w_r$, payload $m_r$ |
| $N$ | nests; nest $n$ has $D_n$ drones, $P_n$ battery packs, $C_n$ chargers |
| $O \subseteq R \times N$ | options: $(r,n)$ is created only if the sortie is energy-feasible and can still meet $d_r$ |
| $\tau_{rn}$ | sortie time, takeoff to back on the pad (min) |
| $\delta_{rn}$ | takeoff to package on the ground (min) |
| $\kappa_{rn}$ | recharge time for the energy the sortie uses: $E_{rn}/P_\text{chg} + \text{overhead}$ |
| $\theta$ | drone turnaround (battery swap, payload load, preflight) |
| $e_{rn}$ | earliest takeoff $=\max(a_r, \text{now})$; $\ell_{rn} = \min(d_r - \delta_{rn},\ H-1)$ latest takeoff |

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
So durations, energy and recharge time of an option are taken from the
**worst forecast hour inside its takeoff window** $[e_o, \ell_o]$, and the
window is cut before the first hour in which the sortie would be infeasible.
Whatever takeoff the solver picks, the plan is never optimistic about the
forecast. (Reality can still be worse than the forecast: the simulator flies
the *actual* wind, and the 2 m/s planning margin exists for that gap.)

## Variables (per option $o = (r,n)$)

* $x_o \in \{0,1\}$: option chosen
* $s_o \in [e_o, \ell_o]$: takeoff minute
* $c_o \ge s_o + \tau_o$: recharge start (may wait for a free charger)
* optional intervals, present iff $x_o = 1$:
  * drone $[s_o,\ s_o + \tau_o + \theta)$
  * charger $[c_o,\ c_o + \kappa_o)$
  * pack $[s_o,\ c_o + \kappa_o)$ (variable length: a pack waiting for a charger is still unavailable)

## Constraints

$$\sum_{n} x_{rn} \le 1 \qquad \forall r$$

$$\textsf{Cumulative}(\{\text{drone}_o : o \in O_n\} \cup F^D_n,\ D_n),\quad
\textsf{Cumulative}(\{\text{pack}_o\} \cup F^P_n,\ P_n),\quad
\textsf{Cumulative}(\{\text{charger}_o\} \cup F^C_n,\ C_n) \qquad \forall n$$

$F_n$ are fixed intervals for units already committed when re-planning (aircraft
in the air, packs on chargers, a drone in inspection, a faulty charger). Packs
still in the air will need a charger when they land, so the planner replays the
nest's first-come-first-served charging for them and reserves that charger time
too. Without it, a re-plan double-books chargers and the plan is optimistic
about when packs come back.

**Why cumulative is exact here.** Drones (and packs, and chargers) at a nest are
identical and every sortie returns to its own nest. For unit-demand intervals,
"at most $k$ overlap at any instant" is equivalent to "the intervals can be
assigned to $k$ individual machines", because interval graphs are perfect
(chromatic number = clique number). So the model never has to choose tail
numbers; `assign_units` recovers them afterwards with a greedy colouring that is
optimal for interval graphs.

**Protection level (optional).** With protection $\pi$, ROUTINE sorties get an
extra cumulative with capacity $\max(D_n - \pi,\ |F^D_n|)$ for drones (same for
packs). It keeps $\pi$ units free for STAT/URGENT demand that has not arrived
yet: a booking limit, as in airline revenue management.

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

For the value-of-information experiment the model is also solved with the
objective $\max \sum_o w_r x_o$ alone. Its proven bound divided by
$\sum_r w_r$ is an **upper bound on priority-weighted service** for the
planning model (integer minutes, worst-hour wind per window), which is the
honest yardstick for "how far from optimal is real-time dispatch".

## Rolling horizon

In the simulator the model is re-solved every 10 minutes, immediately when a
STAT or URGENT request arrives, and after any disruption (abort, storm lifted,
charger fault, drone back from inspection). Only sorties whose takeoff time has
come are executed; everything else is re-planned with the newest information.
The previous plan is passed as a solution hint, which keeps consecutive plans
stable and makes CP-SAT start from a good incumbent. Each re-solve gets a
budget of 0.5 units of CP-SAT *deterministic* time (about 0.1-0.3 s of wall
time on one core) rather than a wall-clock limit, so every run is reproducible
bit for bit on any machine.

The planner never reads the weather-hold schedule. Decisions are only taken
outside holds; when a hold lifts, that event triggers a fresh plan. A test
checks that the first plan of a day is identical with and without the storm.
