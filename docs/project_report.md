# Bengaluru: problem justification and project contribution

Evidence assessment: 17 October 2026. The dated reports below establish collection difficulties and existing responses; they are not a live audit of all city services.

Implementation update, 18 October 2026: a genuine OpenStreetMap extract for part of HSR Layout has now been imported and evaluated with simulated operational demand. See the [real-map guide](real_map.md) and [measured evaluation](evaluation.md) for results and coverage limitations.

## Does the problem exist?

**Collection reliability is a real problem in documented locations. Inefficient routing as its dominant cause has not been established.** This distinction is the basis of this project.

| Evidence | What it supports | What it does not establish |
|---|---|---|
| A May 2026 report describes two-to-three-day doorstep collection gaps in several Bengaluru areas and discusses contractual and administrative difficulties. [Times of India, 6 May 2026](https://timesofindia.indiatimes.com/city/bengaluru/garbage-piles-up-as-door-to-door-collection-falters-across-bengaluru/amp_articleshow/130861525.cms) | Missed collections and unreliable timing are locally documented; causes include factors beyond algorithms. | That every ward has the same problem, or that routes alone caused those gaps. |
| BSWML figures reported in February 2026 showed blackspots decreasing from 1,144 in September 2025 to 823. [Times of India, 17 February 2026](https://timesofindia.indiatimes.com/city/bengaluru/blackspots-down-by-a-quarter-across-bengaluru-in-6-months/articleshow/128433779.cms) | Municipal interventions were making progress while substantial dumping problems remained. | A current October blackspot count, or that all dumping results from missed collection. |
| Kasa Kiosks began operating in late 2025 to accept segregated waste from people who miss doorstep collection. [The New Indian Express, 26 December 2025](https://www.newindianexpress.com/amp/story/cities/bengaluru/2025/Dec/26/kasa-kiosks-roll-out-in-bengaluru-to-tackle-garbage-black-spots) | Household availability and collection timing matter; municipal alternatives already exist. | That kiosks replace scheduled doorstep service or have eliminated dumping. |
| An August 2026 HSR Layout pilot installed GPS in 36 collection autos and described household weight and segregation monitoring. [The New Indian Express, 15 August 2026](https://www.newindianexpress.com/amp/story/cities/bengaluru/2026/Aug/15/project-to-install-gps-in-waste-collection-autos-in-bengaluru) | Vehicle tracking, route adherence and segregation-monitoring initiatives already exist. | That this prototype is the first smart collection system, or that public operational APIs are available. |

## Problem statement

Bengaluru has documented instances of irregular doorstep waste collection, alongside ongoing municipal efforts to improve monitoring and segregation. This project develops and evaluates a capacity-constrained collection scheduler for a small residential area. It prioritizes scheduled and overdue pickups, maintains separation between waste streams, and calculates efficient vehicle routes. Its effectiveness is measured against baseline schedules using collection completion, distance, delay and capacity compliance.

The intended user is a collection supervisor exploring a day's assignments. Household entrance nodes represent door-to-door stops. Bins represent storage and waste demand at households; the model does not assume public bins exist on every street.

## What problems are addressed?

| Operational question | Implemented response | Boundary of the claim |
|---|---|---|
| Which households are due or overdue? | Calendar-based obligations, outstanding-request history and additional fill-triggered requests. | An almost-empty bin never cancels a scheduled collection. |
| Can available vehicles complete those pickups? | Capacity, access, household-window and shift checks with explicit unresolved requests. | The application cannot create missing vehicles or solve contractor disputes. |
| Which order avoids unnecessary travel? | Directed shortest paths, feasible insertion and local improvement, compared with two baselines. | Improvement is measured in synthetic scenarios; no citywide savings percentage is asserted. |
| Will loading preserve segregation? | Dedicated wet/dry vehicles and compatible unloading facilities; contamination flags and follow-up. | Software does not sort mixed waste or compel households to segregate. |
| What happens after a missed visit or breakdown? | Carryover inventory, overdue prioritization and recovery from current vehicle states. | Failed-truck loads need separately arranged recovery; unavailable residents may still miss service. |

More dependable collection could reduce one incentive for roadside dumping. This is a causal hypothesis requiring field validation, not an outcome demonstrated by the simulation. Similarly, preserving separated loads can support downstream recovery, but the prototype does not measure recycling yield or treatment performance.

## Graph algorithms and optimization

Road intersections form vertices and accessible directed road segments form weighted edges. Dijkstra computes shortest-distance paths between relevant locations. NetworkX is used when installed, with an equivalent standard-library heap implementation for offline execution. [NetworkX shortest-path documentation](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.shortest_paths.weighted.single_source_dijkstra.html)

Shortest paths alone do not solve collection scheduling. The vehicle-routing layer assigns households to vehicles and determines order while checking weight, volume, service windows, unloading and return travel. Its objective is lexicographic: maximize completed overdue requests, then scheduled requests, then extra requests, then minimize distance.

Cheapest feasible insertion constructs a route set. Bounded 2-opt and relocation improve feasible candidates. Fixed-order and nearest-neighbour baselines are also retained, so the final choice cannot be worse under that objective for the same input. This is a heuristic, not an exact global optimizer; unresolved requests can reflect its search limitations as well as inadequate resources. Graph shortest paths take O((V + E) log V) per source with a binary heap; results are cached by source and vehicle class. Route insertion and local search evaluate many candidate schedules and are intended for a small pilot, not a city-scale production dispatch system.

## Evaluation and honest conclusions

The included experiment uses 60 households, four vehicles, two waste streams, a depot, two unloading points and seven days of synthetic waste generation. Every method uses the same capacity and service rules. Routes include unloading trips and depot return.

The dashboard and CLI report completed and outstanding requests, distance, working time, unload visits, peak mass/volume utilization, overdue days, pre-collection overflow bin-days, contamination incidents and capacity/stream violations. Pickup windows are hard constraints, so late pickups are rejected rather than hidden in a distance score. Outcome overrides keep planned distance separate from actual completed pickups.

Controlled one-day comparisons share exactly the same requests. Weekly comparisons share generated demand, but each method's missed waste carries into its own future inventory. This distinction prevents misleading claims when daily request sets differ. No monetary, fuel, emissions, health or recycling benefits are calculated without the necessary measured inputs.

Included tests check directed paths, road access, mass and volume limits, oversized loads, unloading hours, household windows, depot return, no-fleet cases, overdue carryover, stale observations, pickup outcomes, failure recovery and reproducibility. Separate dashboard tests exercise the main interactions when Streamlit is installed.

## Limitations and validation before a pilot

The model is limited to wet/dry household collection. Sanitary, hazardous, biomedical, construction and other waste streams are outside this simulation; this is not a complete municipal compliance system. Defaults are experimental settings rather than claims about official collection schedules. Road data, loads, capacities and travel times must be replaced with verified local measurements before operational use.

Missing fill observations use a labelled model estimate derived from synthetic demand. Estimation uncertainty, live traffic, facility queues/capacity, worker breaks and vehicle rescue are not modeled. Household windows must be measured; choosing shorter routes cannot fix residents being unavailable during all feasible hours.

For one accessible residential collection beat:

1. With consent, observe scheduled versus actual arrival times, missed pickups, route order, unloading trips and segregation handling over several collection days.
2. Discuss recurring difficulties with residents, collectors and a supervisor. Distinguish routing issues from staffing, contract, equipment, access and household-availability issues.
3. Record anonymous household locations, both mass and volume estimates, vehicle specifications, accessible roads, real service windows and compatible unloading locations.
4. Replay the same observed days against the observed baseline without changing staffing or obligations. Review route feasibility with workers before considering a limited field trial.
5. Report coverage and remaining waste alongside travel, including negative or neutral results. Claim practical improvements only after observed pilot performance supports them.

If the main constraint is contractual disruption or unavailable staff, state that finding. The project's defensible contribution is a tested scheduling and evaluation tool, not a claim that an algorithm can solve all of Bengaluru's waste-management problems.
