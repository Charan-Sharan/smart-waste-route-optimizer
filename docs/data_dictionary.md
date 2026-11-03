# Data dictionary and model assumptions

All CSV files use UTF-8, a header row, and decimal numbers without unit suffixes. Time is minutes after midnight (390 = 06:30; 750 = 12:30). Day zero is the start of the synthetic week, not a real calendar date. Collection calendars repeat every seven days.

## Files

| File | Fields |
|---|---|
| `nodes.csv` | `id`, `x`, `y`: unique road node and illustrative plotting coordinates. Coordinates are not longitude/latitude; lengths come from roads. |
| `roads.csv` | `source`, `target`: directed endpoints; `length_m`, `travel_min`: positive distance and travel duration; `allowed`: semicolon-separated vehicle classes (`small`, `large`). Add a separate reverse edge for a two-way road. Parallel duplicate endpoint pairs are rejected. |
| `households.csv` | `id`, `node`; `window_start`, `window_end` including service completion; `wet_bin_l`, `dry_bin_l`; `wet_days`, `dry_days` as semicolon-separated integers 0–6; `service_min` per pickup task. |
| `vehicles.csv` | `id`, `stream` (`wet` or `dry`), `capacity_kg`, `capacity_l`, `depot`, `shift_start`, `shift_end`, `access_class`, `available` (`0` or `1`). Each vehicle carries one stream. |
| `facilities.csv` | `id`, `node`, `stream`, `open_min`, `close_min`, `unload_min`. Unloading must finish before closing. |
| `demand.csv` | `day`, `household`, `stream`, `generated_kg`, `generated_l`, `observed_day`. One record per day/household/stream, including zeros. An empty observation day means unavailable; a value older than one day is labelled stale. |

IDs must be unique within their tables. Referenced nodes and households must exist. Loads, timings and coordinates must be finite; bin and vehicle capacities must be positive. All demand days from zero through the last day must be complete. Invalid files produce an actionable validation error instead of a partial run.

## Demand and service

Inventories start empty. Each day's generated mass and volume are added to uncollected inventory. There is no automatic disposal of overflow: waste above bin capacity remains in the modeled backlog. The dashboard marks a bin-day as overflow when its pre-collection inventory exceeds its capacity; this is not an estimate of roadside dumping.

Scheduled requests remain due irrespective of fill. Missed or partially collected requests become overdue the next day. A full pickup clears the pending request and updates last successful pickup. On a non-scheduled day, reaching the configurable fill threshold creates an additional request. Pending extra requests also become overdue if not completed.

The demonstration defaults to daily wet service, alternate-day dry service, six-hour shifts and an 80% additional-pickup threshold. **These are experimental inputs, not verified citywide rules or actual Bengaluru truck specifications.** Both weekday calendars and vehicle data are editable.

Mass and volume are independent routing inputs. The sample generator uses explicit assumed densities (0.45 kg/L wet; 0.085 kg/L dry) only to construct its synthetic numbers. The routing engine never converts a bin-fill percentage into kilograms automatically.

For missing/stale observations, the synthetic demand ledger remains the planning estimate and is labelled as such. This is an idealized estimate, not a calibrated forecasting algorithm. A field deployment must measure estimation error and reserve capacity accordingly. The present experiments do not demonstrate robustness to unknown actual loads.

## Routes and optimization

Shortest-distance paths are computed on the accessible directed graph. Travel time is summed along that path. The engine does not search a longer but faster alternative if the shortest-distance path misses a window. Travel times are fixed, with no live traffic feed.

Routes start at the depot, unload before a new task would exceed either capacity, unload remaining material at the end, and return to depot within the shift. For multiple compatible facilities, choose the feasible facility minimizing distance to it plus distance to the next destination. Facility capacity, queues, worker breaks and fleet balancing are not modeled.

Oversized requests are split into equal-mass/equal-volume tasks sized using an actual compatible vehicle's paired limits. Each task incurs the full household service duration. A split request is scheduled atomically; if greedy insertion cannot place every part, the tentative parts are discarded and the request is reported unresolved.

Fixed-order baseline: households ordered by anonymous ID (the sample IDs follow street order), appended to the first feasible vehicle by ID. Nearest-neighbour baseline: choose the next household nearest to a compatible vehicle's current final pickup, append to a feasible vehicle, and check the entire route including unloads. Optimizer: priority-ordered cheapest insertion plus up to three rounds of feasible 2-opt and relocation, followed by another insertion attempt for unresolved requests. Baselines remain candidates in final selection.

## Outcomes and failure recovery

Pickup outcome overrides apply to a planned completed request: `collected` = 100%, `partial` = 50%, `unavailable` = 0%, `contamination` = 0%. Mixed waste is flagged for follow-up, never relabelled as segregated. Travel metrics remain the planned itinerary even when an actual pickup fails; the model does not pretend to measure actual fuel or distance saved by a failed visit.

Recovery is a separate planning scenario before these outcome overrides. The failed truck's selected time snaps backward to its last completed visit. Other trucks finish the next visit if they were in motion or servicing a household, and then replan from that location/time with their carried loads. Completed quantities are subtracted from remaining requests. Stranded material on the failed truck is already collected from households but still requires separate unloading/recovery; the prototype does not invent a rescue vehicle. Recovery distance refers only to subsequent routes.

## Comparison interpretation

Within a single `Router.compare` call, all candidates receive identical requests, fleet, windows and facilities. The optimized result is no worse than either retained baseline under its lexicographic objective; it may travel farther when it completes higher-priority requests.

In seven-day policy experiments, exogenous generated demand and fleet are identical, but each policy has its own backlog. Later daily pickup sets can therefore differ. Use the dashboard's **Compare identical inputs** action to isolate route effects on one fixed request set. Weekly counts are service requests, not distinct households or unique bags of waste; an unresolved household can appear on several days. Compare final remaining mass as well as completion counts.
