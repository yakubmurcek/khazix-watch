# Methods

How the page's statistics are computed, what data they rest on, and how well they hold up. Research date 2026-12-01
unless noted. Scripts behind each number are in `scripts/research/` (see its README); the page's own code is
`scripts/fetch.py` and `scripts/insights.py`. Where an earlier analysis was superseded, the current figure is the one
the page code uses and the older one is marked.

## Definitions and data

- **Gap** = Kha'Zix's win rate minus the win rate of the average champion in the same games (Lolalytics' "Average
  Emerald+ Win Rate" sentence, per rank). **Delta** = gap this patch minus gap last patch. All figures are in
  percentage points (pts).
- **Sampling error** of a win rate near 50% on n games: SE = sqrt(2500 / n) pts. Checked against the observed spread of
  untouched champions: dispersion factor 0.97, so the binomial SE is adequate.
- **Data.** Lolalytics jungle build pages and tier lists (Emerald+ unless noted), patches 16.13-16.23 (Lolalytics keeps
  only ~11 patches), all 173 champions; Kha'Zix plus 31 other junglers' build pages; each build page's daily `graph`
  (a rolling 35 days, so two patch starts); riftpatchnotes change history for every champion (5.1-26.23); 8 Wayback
  Machine reads of Lolalytics (14.12-15.14); about 6k r/KhaZixMains posts and comments via Arctic Shift; the Hugging
  Face dataset AngryBacteria/league_of_legends (12.7k EUW matches with timelines, patches 13.6-14.24, no ranks). About
  1,300 Lolalytics requests in total, capped and 1-2 s apart.
- Patch names: Lolalytics uses game versions (16.23); Riot and players say 26.23. Same patch.

## Verdict band and live threshold

- **Question.** Did a patch make him stronger or weaker, beyond normal patch-to-patch movement?
- **Data.** Per-patch gap and games from the Emerald+ jungle build page. Calibration: tier lists 16.13-16.23 for all
  champions, split by Riot's label for each champion-patch (buff, nerf, mixed, untouched). Scripts: `h_analyze.py`
  (calibration), `m_seq.py` and `m_seq_emp.py` (live threshold).
- **Method.** A delta is called real when |delta| > z * sqrt(SE^2 + drift^2), with SE the combined sampling error of both
  patches. Drift is how far a champion moves between patches with no change of its own (meta, other champions, items).
  The page estimates it from his own finished patches with nothing in them for him (no change of his own, no item or
  rune hit, no jungle change), by the method of moments, and shrinks that toward the pooled 0.23 on the variance scale:
  drift = sqrt(max(0, (n * own + 10 * 0.23^2) / (n + 10))), own = mean(delta^2) - mean(SE^2), clipped only after
  shrinking (`fetch.py` `drift_of()`).
  z = 2 for a finished patch. The live patch is re-checked every 6 h, which is optional stopping, so it uses z = 2.54.
  A patch with fewer than 20k games (about two days) gets no verdict.
  Live threshold: model delta_t = D + e_prev + e_t with e_t Brownian in games (Cov = sigma^2 / max(n_s, n_t)); the
  false-claim rate is P(sup |Z_t| > c), not P(|Z| > c), and c* solves it for 4.55% (the two-sided rate at z = 2).
- **Result.**
  - Calibration of the finished-patch band: untouched champions beyond the band 4.0% (nominal 4.55%); buffs 59% (mean
    +0.80), nerfs 69% (mean -0.90), mixed changes 27%. Wrong direction: 2 of 118.
  - Optional stopping at z = 2: modelled false-claim rate 15.7% over a 21-day patch checked every 6 h (11.2% for daily
    checks over 14 days). Replay on untouched champions, daily looks: ever claimed 6.3% vs 2.4% at the final look
    (16.22), 4.5% vs 0.7% (16.23), i.e. 2.7-6x; lower than modelled because the real null z had sd 0.75-0.97.
  - c* = 2.54 for 6-hourly checks over 21 days (2.60 near-continuous). At 2.54 (model): live false claims 4.55%,
    take-backs 2%, final power unchanged; the first live call on a 0.8-pt change comes around day 4.5 instead of 2.75.
- **Caveats.** Drift enters as noise, so the band tests "something unusual happened", not "he got weaker": the posterior
  P(weaker) was 98% (26.16), 97% (26.17) and 88% (26.23), all inside the band. The page therefore says "Within normal
  patch-to-patch movement" rather than "no change". His own drift estimate rests on few deltas (9 at the time, 95% CI
  [0, 0.34]); pooled over untouched champions it is 0.23 pts. Hence the shrinkage above: with 4 untouched patches (16.23)
  the result is 0.21 pts. The delta is a difference-in-differences against the average champion and assumes a stable player
  population, which a buff's pick surge breaks (see "Typical size of a change").

## Typical size of a change

- **Question.** How much does a buff or nerf usually move win rate, and does a bigger number mean a bigger effect?
- **Data/Method.** Same calibration set. Profile-ML hierarchical model (Gaussian marginal) of delta by Riot's label, with
  and without change-size covariates, compared by leave-one-out error. Scripts: `d1_dose.py`, `d1_overshoot.py`,
  `m_hier.py`.
- **Result.** Buff +0.80 (between-change sd tau 0.54), nerf -0.91 (tau 0.81). Size covariates hurt out of sample: label
  alone LOO MAE 0.708 vs 0.731 with size. Size predicts the pick-rate jump (r 0.32), not win rate (r 0.10). A fair preview
  line is "nerfs usually cost about 0.9 pts (80%: -2.0 to +0.2)". Pick follows the label, not results: buffs x1.20-1.25
  pick even when win rate does not move, nerfs x0.85-0.88 (`h4_analyze.py`). Kha'Zix 26.19 buff: pick x1.44, win rate
  among the worst of 73 buffs, P(helped) 49%.
- **Caveats.** One season of patches. Riot nerfs in steps (nerf followed by nerf within 3 patches 19.2% vs 13.0% base),
  so consecutive deltas are not independent.

## Live-patch forecast

- **Question.** Where will the live patch's gap end, given the first days of games?
- **Data.** Daily `graph` rows of build pages (35 days: two patch starts), Riot's patch schedule for the patch length.
  Scripts: `h_analyze.py`, `d1_forecast.py`; page code `fetch.py` `forecast()`.
- **Method.** Normal prior updated with the games so far, then mixed with the observed gap by the share of the patch
  already played. Shown from day 1 for an untouched champion, from 20k games after a direct change.
  - prior mean m = 0.014 + 0.968 * last gap + label effect (buff +0.79, nerf -0.88, mixed -0.07, none 0); prior sd s =
    0.30 / 0.62 / 0.90 / 0.69 (none / buff / nerf / mixed);
  - data: g games, gap so far r, variance v = 2500/g + 0.03^2 (0.03 = in-patch drift);
  - post_var = 1/(1/s^2 + 1/v), post = post_var * (m/s^2 + r/v);
  - G = games per day * patch length, w = g/G; F = w*r + (1-w)*post;
    sd = (1-w) * sqrt(post_var + 0.03^2 + 2500/(G-g)); 80% range F +- 1.28 sd.
- **Result.** Shrunk forecast MAE 0.23 on day 1 (raw gap 0.52) and 0.20 on day 2; 80% ranges covered 83-87%. The implied
  shrinkage k0 = 2500 / (V_t + se_prev^2) is ~30k games untouched, 6.2k after a buff, 3.0k after a nerf, matching the best
  hand-tuned value. Kha'Zix 16.23: day-2 forecast -0.62 [-0.90, -0.34]; actual on day 12 -0.75.
- **Caveats.** Only two patch starts were available, so coverage is a rough check. The label effects here (+0.79/-0.88)
  come from the regression used for the prior; the hierarchical model above gives +0.80/-0.91.

## Nerf odds (Riot's 2020 balance framework)

- **Question.** Is he likely to be nerfed or buffed in the next two patches?
- **Data.** Lolalytics tier lists `all`, `platinum_plus` and `d2_plus`, 16.13-16.21 (patches whose next two patch notes
  exist), 1,557 champion-patches; Riot's buff/nerf labels from riftpatchnotes. Scripts: `backtest.py`; ranking check
  `h4_analyze.py`, `h4d_analyze.py`.
- **Method.** Riot's Champion Balance Framework (2019-05-30, updated 2020-06-30; no public update found for 2024-26):
  nerf when over the line in any group, buff only when under in all. The win-rate line slides from the higher to the
  lower value as ban rate rises over the range given.

| Group (Lolalytics cut) | Nerf line | Buff line |
|---|---|---|
| Iron-Gold (`all` - `platinum_plus`) | WR 54 -> 52.5% at 7 -> 35% bans | WR < 48.5% in Iron-Diamond 3 |
| Platinum-Diamond 3 (`platinum_plus` - `d2_plus`) | WR 53.5 -> 52% at 0 -> 35% bans | (same line) |
| Diamond 2+ (`d2_plus`) | ban > 50% two patches, or WR 54 -> 52.5% at 7 -> 35% | pick+ban < 7.5% |
| Pro play | presence > 95% one patch / > 85% two | presence < 5% (not read) |

Groups are cut by subtracting tier lists; a bracket's games = median games / pick rate. Each champion-patch is binned
by its distance to the nearest nerf line; outcome = Riot "nerf" label in one of the next two patches (mixed changes not
counted).

- **Result.** Historical rates (in-sample, no held-out period), as used by the page (`NERF_BINS` in `insights.py`):

| Distance to nearest nerf line | Nerfed / champion-patches | Distinct champions |
|---|---|---|
| over the line | 6 / 11 | 5 |
| 0-1 pt under | 9 / 68 | 20 |
| 1-2 pts under | 20 / 250 | 61 |
| 2-4 pts under | 38 / 913 | 136 |
| > 4 pts under | 9 / 315 | 62 |
| all (base rate) | 82 / 1,557 (5.3%) | |

Under both buff lines: buffed 28 / 161 vs 137 / 1,557 overall (8.8%). Kha'Zix 16.23: 4.2 pts under the nearest nerf
line (Diamond 2+); Iron-Diamond 3 win rate 47.9% is under the buff line, but Diamond 2+ presence 10.5% blocks a buff.
The lines sort well: nerf AUC rises from 0.46 to 0.74 with them, and on the next patch (26.24) all six nerfed champions
were in the top 31 of 173. A per-patch model on the same lines gave him nerf 0.9%, buff 4.3%.

- **Caveats.** These are historical rates, not validated probabilities: the bins were set and counted on the same
  patches. The top bin rests on 5 champions. The page's 95% range (Wilson) treats champion-patches as independent;
  nerfs cluster on a few champions, so the real range is wider. Bins 0.5 pts wider or narrower move the rates by a few points. The
  framework is from 2020 and the pro-play line is not read. Win-rate forecasts beyond the lines barely beat persistence;
  even knowing Riot's decisions in advance helps little.

*Superseded:* an earlier version used other proxies (`all` / `emerald_plus` / `d2_plus`, buff below 49%) and gave over the
line 5/7, base 5.3%, buffed 20% vs 8.8%, Kha'Zix 4.05 pts under. An earlier count with the same method gave
10/71, 37/911, 9/314 and 28/164 for the bins above; the table shows the counts the page uses.

## Rank curve vs the average champion

- **Question.** Is he weak in low ranks / is he a high-elo champion?
- **Data.** Lolalytics jungle build page per rank, 16.23, fetched 2026-12-01; rank effects of nerfs from per-rank tier
  lists 16.13-16.23. Scripts: `m_fdr.py` (curve z-scores), `h2_analyze.py`, `h2_h8_check.py`, `d1_ranks.py`, `d2_h8.py`.
- **Method.** His win rate minus that rank's "Average X Win Rate", with SE per rank. The page shows one point per rank up
  to Diamond and Master+ combined (Grandmaster and Challenger have a few hundred games a patch each).
- **Result.** Iron -5.02, Bronze -4.00, Silver -2.72, Gold -2.60, Platinum -1.31, Emerald -0.97, Diamond -0.25, Master
  -0.13, Grandmaster -0.47, Challenger -2.42 (494 games, +-2.2). Weak below Platinum, about average from Diamond up.
  Nerfs also hit ranks unevenly, for all champions: Iron -0.52 rising nearly monotonically to Master+ -1.10 (two rank
  cuts give Iron-Gold -0.67 to -0.77 and Diamond+/Master+ -0.97 to -1.08); buffs are flat. Not explained by adaptation
  speed, regression to the mean, Riot targeting or what was changed; high-elo players drop nerfed champions harder.
- **Caveats.** A first version used Lolalytics' `header.avgWrDelta`, which is the champion's win rate at the
  game-averaged tier, not a comparison with the average champion; those numbers are withdrawn, as is an earlier
  quoted range of Iron -7.65 to Challenger +5.35, which does not match the corrected curve.

## Why sites disagree (the baseline)

- **Question.** Why do sites give different win rates and tiers for the same patch? (~13 r/KhaZixMains threads.)
- **Data.** Lolalytics Emerald+, Platinum+ and all ranks, op.gg, live; League of Graphs and lolstats.gg read manually
  per patch (`data/site-readings.json`). Page code `insights.py` `sites()`.
- **Method.** Lolalytics files each game under each player's own rank, so a bracket's average champion is not at 50%,
  and it prints that average. A "fair" number puts each site on the same footing: WR - bracket average + 50. op.gg does
  not publish its average, so its fair number is unknown.
- **Result.** Same day: League of Graphs (Platinum+) rated him E tier at 48.9%, Lolalytics Emerald+ 51.07% and B+/A-.
  lolstats.gg says he "performs equally well across all ranks" next to its own raw chart running from 39% (Iron) to 56%.
- **Caveats.** Lolalytics' `header.avgWr` / `avgWrDelta` ("Game Avg WR") is not a baseline and is never used.

## Counters and best ban

- **Question.** Which junglers are hardest for him, and which ban gives the most back?
- **Data.** Lolalytics `enemy.jungle` rows: [champion, his WR vs them, delta, matchup effect with both champions'
  overall strength removed (Lolalytics "Delta2"), meet %, games]. Page code `insights.py` `counters()`; checks
  `m_fdr.py`; enemy-buff effect `h2_analyze.py`.
- **Method.** Normal-normal empirical Bayes. Noise variance per row 2500/games; true spread tau^2 = observed variance -
  mean noise variance, from rows with >= 200 games; each row is pulled toward 0 by tau^2 / (tau^2 + 2500/games).
  Ranking uses the shrunk matchup effect (who is hard for him, not who is strong in general), among matchups with >= 300
  games. Ban value = meet rate x shrunk (his WR vs them - his average WR), i.e. points of win rate per game returned.
  Thin matchups (50-300 games) moved >= 5 pts by shrinkage are shown as flukes.
- **Result.** On raw win rate (an earlier pass, 16.23): true spread sd 2.14 pts, noise sd 1.62; Twitch 70.5% raw on 112 games shrinks
  to 54.4%; Naafiri 47.3% on 4.8k games is the hardest common matchup. On the matchup effect (current): Rengar -3.1,
  Naafiri -2.7, Hecarim -1.6. Rengar vs Naafiri for "hardest" is effectively a tie (simulated probability of being the
  hardest 64% vs 34%, `m_fdr.py`). Of the "easiest", Zaahen and Taliyah are indistinguishable from 0. The page
  therefore lists a matchup (and a ban) only when the shrunk effect is beyond 1.96 posterior sd; on 16.23 that leaves
  Sylas and Kayn as easiest. Bans are worth little anywhere: the best returns +0.15 to +0.26 pts per game (see climb levers). Buffs to enemy junglers barely
  reach him: worst case a Naafiri buff, -0.10.
- **Caveats.** Bradley-Terry adds nothing over Delta2, which already removes both champions' strength.

## Items vs finish minute

- **Question.** Which items really do better, given that late items look better simply because the game lasted?
- **Data.** Build page `popularItem` rows [item, WR, pick %, games, completion minute], finished items with >= 2,000 games.
  Page code `insights.py` `item_timing()`; adoption `h4_analyze.py`.
- **Method.** Games-weighted least squares of WR on finish minute. Each item is compared with a line fitted without it;
  its z is the residual over sqrt(its SE^2 + the line's error at its minute), and the page draws it only if it survives
  Benjamini-Hochberg at q = 0.05 across all items tested. Items bought into specific enemies (healing, shields, magic
  damage) are flagged as reactive.
- **Result.** An earlier unweighted fit (16.23, 15 items): WR rises ~0.46 pts per minute of completion. Residuals:
  Guardian Angel +4.0, Hubris +2.0, Profane Hydra +0.8, Voltaic Cyclosword -0.6, Serpent's Fang -4.1, Mortal Reminder
  -5.0. On the current fit, BH removes the Voltaic claim (z -1.94). In Emerald, Youmuu's first at the same finish
  minute is -2.7 [-3.4, -2.0], but only 4 of the 8 control junglers build it, so the comparison is weak. Adoption:
  buffed items are picked up at once, nerfed ones dropped over ~3 patches (47% in the first); popularity does not
  erode an item's edge (-0.02 pts per doubling).
- **Caveats.** The slope is mostly about being ahead (an item finished early means a lead), not game length. The early
  residuals predate the weighted leave-one-out fit and are illustrative; the page recomputes them per patch, so the
  Voltaic z (-1.94) and its earlier residual (-0.6) come from different fits.

## Climb levers per rank

- **Question.** Which choices are linked to winning more as Kha'Zix in each rank, specifically for him?
- **Data.** Lolalytics jungle build pages per base tier (disjoint, so rank groups can be summed): Kha'Zix 16.13-16.23
  and 8 control junglers 16.21-16.23 (287 requests). Teammate rows from Lolalytics' team endpoint. Output with grades:
  `docs/research/climb-levers-2026-12-01.json`; scripts `c_fetch.py`, `c_levers.py`; teammate and engage
  checks `d2_h9.py`, `h2_synergy_compare.py`, `d2_peel.py`, `d2_engage_rep.py`, `d2_yuumi.py`.
- **Method.** Contrasts within (tier, patch), pooled; one Benjamini-Hochberg pass at q = 0.05 over 2,019 tests (656
  survive: at 100k+ games most differences beat noise). "Unique to Kha'Zix" = his contrast vs the controls' mean, tested
  against the controls' real spread (1 of 1,770 passes). "Worst/best of 9" = beats noise vs the controls' mean and is
  the most extreme of the 9 junglers. Only rows that replicate are kept.
- **Result.**

| Rank (games) | Lever | Effect, WR pts [95% CI] | Grade |
|---|---|---|---|
| Iron-Silver (363k) | Ban Malzahar / Cho'Gath | +0.13 / +0.12 per game | worst of 9 |
| | Ally Zed or Yasuo mid | -0.8 [-1.3, -0.3] | synergy, specificity unchecked |
| Gold-Plat (641k) | Enemy Yuumi | -3.8 [-5.4, -2.2], others +0.5; ban +0.08/game | unique to Kha'Zix |
| | Max E second (QEW vs QWE) | +0.6 [0.2, 1.0]; others lose 1.5-2.5 leaving default | best of 9, maybe win-more |
| | Ban Naafiri / Kai'Sa / Cho'Gath | +0.15 / +0.13 / +0.13 per game | worst of 9 |
| | Ally Zed or Yasuo mid | -1.7 [-2.2, -1.3] (8% of games) | synergy |
| Emerald (277k) | QEW | +1.45 [0.9, 2.0] | best of 9 |
| | Ban Thresh / Kai'Sa | +0.22 / +0.21 per game | Thresh shared; Kai'Sa worst of 9 |
| | Youmuu's first (same finish minute) | -2.7 [-3.4, -2.0] | worst of 9, weak |
| Diamond (136k) | Ban Thresh | +0.26 [0.19, 0.33] per game (he -4.0 vs Thresh, others -2.0) | largest ban value |
| | QEW | +1.3 [0.6, 2.0] | best of 9 |
| | Ally Nautilus | -2.2 [-3.4, -1.1] | synergy |
| Master+ (102k) | Enemy engage support (Alistar, Leona, Nautilus, Rell, Rakan) | -3.6 [-4.4, -2.9] in 19% of games = -0.70/game; others -2.1; replicates 16.13-20 (-3.1) | worst of 9 |
| | QEW | +1.15 [0.4, 1.9] | best of 9 |
| | Ban Nautilus / TF / Rengar / Naafiri | +0.15 / +0.13 / +0.12 / +0.12 per game | worst of 9 |

Not levers for him (shared with the controls, or selection): Mosstomper (+1.6 to +2.4 for him, controls +1.0 to +1.5;
this withdraws an earlier "+2.1 +- 0.8, best underplayed pet" result), First Strike over Dark Harvest, the Youmuu's /
Edge of Night / Serpent's Fang lows, engage supports below Master+. Ghost + Smite in Iron-Silver is +2.7 (most extreme
of 9, replicates) but rare (1.4% of games) and selection-prone.

- **Caveats.** Choices are self-selected: QEW may be win-more (players say so; z = 3.1 for QEW 52.2% vs QWE 51.1% in
  Emerald+ does not remove selection). Teammate rows have no control junglers. Emerald is not independent of the Emerald+
  data in which the engage, Braum and Zed effects were first found (Emerald+ teammates: 43 of 519 cells survive FDR,
  0 of 219 unique to him; enemy engage -1.98, placebo p 0.049, replicating on 16.13-20 at -1.56 over 193k games).

## Ideas tested and dropped

| Idea | Result | Why dropped |
|---|---|---|
| Win rate by game length (`objbase.py`) | Buckets 0-15, 15-20, 20-25, 25-30, 30-35, 35-40, 40+ min: 50.8, 49.3, 47.5, 50.9, 52.7, 53.1, 51.5. Vs 25 most-played junglers (bucket minus own overall): 20-25 min -3.6 vs median -0.2, 35-40 +2.1 vs +0.6; late minus early +3.9, 5th most late-scaling of 25 | Well covered elsewhere (nerfplz scaling list: T2, +1.2 / +1.6, 77,878 games; MetaBot; op.gg) |
| Evolve order (`d3_checks.py`) | League of Graphs (Plat+, 65k games): QWE 25.1% / 64.8% WR, QEW 20.6% / 63.1%, QER 13.6% / 61.9%, QWR 11.9% / 61.0%. First evolve Q 81% at ~8 min; second evolve vs win null after gold adjustment (n 470) | Shown elsewhere; only games reaching 3 evolves (WR 56-65%), survivorship |
| "Buff paradox" (more pick, lower WR) | 26.19: pick 5.49 -> 7.89%, gap -0.61 -> -0.84. For unchanged champions, doubling pick moves WR +0.2 (r 0.07, n 1,363); 26.19 residual -1.01 (z -1.3) | Within normal spread |
| Nerfed champions were falling anyway (`h_analyze.py`) | Matched untouched -0.07 vs nerfed -0.97: ~7% regression to the mean; no rebound next patch | Effect is real |
| Riot overshoots and walks back (`d1_overshoot.py`) | Buff -> nerf within 3 patches 12.6% vs 11.3% base | No overshoot |
| His enemies changed, not him (`h2_analyze.py`) | Enemy/teammate side sd 0.08 vs his moves 0.27 (26.15 Kai'Sa surge cost ~0.22) | Too small |
| Decompose each patch move (`d2_drivers.py`, `d2_pace.py`) | 41% sampling noise; enemies, items, runes, rank/region mix, flex <= 7% each. Game pace r 0.75 (+0.28 per pt of games >= 30 min), but ~8 drivers tested | Inconclusive |
| Players react to buffs within days (`h_analyze.py`, `d1_ranks.py`) | Buffs reach 87-123% of their pick plateau on patch day, nerfs 39-69% (2 patch starts); high elo reacts more (nerf pick -16% Master+ vs -8% Iron), not faster | Not needed on the page |
| Kill-threshold math (`killmath.py`, `d3_danger.py`, `d3_extra.py`) | Isolated full combo 26.23: 94% of an ADC's HP at 14 min, 123% at 20, 136% at 25; patches 26.13-23 moved it 0.2-5 pts, assumptions 15-30. Q formula matches 5,220 real kills (ratio peaks 1.000 and 2.103 isolated) | Kill power does not track WR (26.21: -5 pts of combo, WR +0.35) |
| Lead conversion, 2023-24 EUW matches (`d3_analyze.py`, `d3_checks.py`) | Gold vs enemy jungler +351 at 15 min (2nd of 44), +726 at 25 (1st), yet WR 4.5 +- 2.3 below what the lead predicts; +1k at 15 -> 52% (n 124, others 62%); -2k -> 9% (n 32, others 26-27%*) | Old patches, 470 games, no ranks, ~10 seed accounts in 2/3 of games |
| Do mains read his strength right? (`h4d_classify.py`, `h4d_analyze.py`) | LLM labels of r/KhaZixMains (85% agreement on 40 hand checks, 70% on the claims that matter): "strong" share 58% at gap +0.77 (2024-25) vs 36% at -0.36 (2026), z 2.1, but n 26 on the earlier side | Inconclusive |
| Kalman filter, survival by minute, causal RD, Robbins confidence sequences | Gain 0.8 (barely smooths); selection by minute; delta is already a DiD; confidence sequences 32% power | Not worth it |
| Snowball profile, draft check | First blood 50.8% (5th of 25), converts like an average jungler; draft check weak | Little signal |
| Riot API | Needs a production key for a public site; dev keys expire daily | Not used; candidate data: death-recap damage, gold-lead conversion per patch |

\* Two passes over the same data gave 27% and 26% for other junglers at -2k gold.

## Sources

- Lolalytics build page: https://lolalytics.com/lol/khazix/build/?lane=jungle&tier=emerald_plus&patch=16.23
- Lolalytics tier list: https://lolalytics.com/lol/tierlist/?lane=all&tier=emerald_plus&patch=16.23
- Lolalytics teammate endpoint (needs `Referer: https://lolalytics.com/`):
  https://a1.lolalytics.com/mega/?ep=build-team&v=1&patch=16.22&c=khazix&lane=jungle&tier=emerald_plus&queue=ranked&region=all
- riftpatchnotes change history: https://www.riftpatchnotes.com/lol/champion/khazix
- Riot, Champion Balance Framework: https://www.leagueoflegends.com/en-us/news/dev/dev-champion-balance-framework/
- Riot, framework update (2020): https://www.leagueoflegends.com/en-us/news/dev/dev-balance-framework-update/
  (numbers are images; text: https://devtrackers.gg/leagueoflegends/p/e1c0d421-dev-balance-framework-update)
- Riot, balancing for pro play: https://www.leagueoflegends.com/en-us/news/dev/dev-balancing-for-pro-play/
- Arctic Shift Reddit archive: https://arctic-shift.photon-reddit.com/api
- Match timelines: https://huggingface.co/datasets/AngryBacteria/league_of_legends
- Comparison sites: https://www.leagueofgraphs.com, https://op.gg/lol/champions/khazix/build/jungle, https://lolstats.gg,
  https://nerfplz.com/lol-scaling-tier-list/
- Riot developer portal: https://developer.riotgames.com