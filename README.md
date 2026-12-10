# SNF reports

Reports for the SNF group in Prosperous Universe, built from FIO.

- `fio_report.py` - the daily in/out of every member of the group (production lines and workforce) per material and per base: surplus and deficit.
- `tools/fio_dump.py` - downloads the raw FIO data of the group, to study its structure.

The FIO API key comes from the environment (`FIO_KEY`), never from the code.

## All / MOR / HUB

Every base carries its exchange in `region` of the report (`fio_report.exchange_region`): HUB when the system of
the planet is fewer jumps from Hubur (TD-203) than from Moria (OT-580); every other base is MOR - equal jumps,
one the jump map of FIO does not reach (WX-031a) or a planet id that cannot be read.
The split is by the planet's natural id (FIO `/sites`, the last column of the corp sheet), never by its name.
The build log ends with "N bases without a planet id" - not 0 means the split has broken for those bases.
The page sums only the bases of the chosen exchange; data without `region` hide the choice.
Tests (not run by the build - run them by hand after a change of the split): `python -m unittest discover -s tests -v`;
`SNF_SYSTEMS` = a FIO `/systemstars` dump adds the check of the split accepted on 28.11.2026, a snapshot of the
corp sheet in `_local/<member>/` the check of its planet ids.

## Technology

The Technology list in the bar (every tab) keeps only the materials that a building of that technology takes in or
gives out in the group's bases - the expertise FIO gives the building (`/building/allbuildings`, e.g. METALLURGY).
The buildings come from the orders the burn counts (`fio_report.queued_orders`; the building is the start of the
recipe name, "SME:..."), for a member from the corp sheet from the recipes its keys match. One list for the whole
group, both exchanges. A material that gets none so (only the workforce uses it, e.g. PWO) gets the expertise of the
buildings that make it in the game (allbuildings Recipes); an ore nobody in the group extracts or uses has none.
It is the third field of `materials` in the data; data built before it hide the list.
Tests: `tests/test_technology.py`.

## External changes

The External tab: a member marks what the game does not show - a deficit covered by a supplier outside the group,
or a surplus already sold outside - per material and exchange (MOR / HUB), with the quantity per day and the source.
Matrix, Member and Who can supply count what is left (a deficit only up to zero, a surplus only down to zero) and
mark the changed cell with a blue corner (◆ in Member); the tooltip gives the number from the game, the change and
its source. A single base in Member is shown without them. No validity date (Stokich, 29.11.2026).

The entries are `external.json` in the private repo `stokovich/snf-external`, read and written by the page through
the GitHub API - a save shows at once, every save is a commit there. The token is the secret `EXTERNAL_TOKEN` of
this repo: fine-grained, `snf-external` only, Contents read and write, no expiry; `tools/encrypt.py` puts it in the
encrypted report next to the dispatch token, so only those who know the password get it. Without the secret the tab
says "not set up" and the numbers are the game's. A file the page cannot load hides all external changes and the
page says so above the members - never a half-applied set. Two saves at once: the page always saves onto the newest
file and retries once when GitHub refuses the old version.

## FIO in the middle of an update

A build that asks FIO while the game is sending it a member's production can get orders without their outputs
(29.11.2026 09:46: STOKOVICH with all the inputs and almost no outputs). `fio_report.incomplete_orders` counts them;
the member's production is asked again up to three times, 20 s apart, and if it is still incomplete the build stops
("FIO gives production orders without outputs") and the site keeps the previous build.

## The hourly rebuild

GitHub runs the `schedule` of `.github/workflows/build.yml` late or not at all (25.11.2026: one run in five hours),
so the hourly rebuild is started from outside: cron-job.org, job "SNF reports - hourly build", every hour at :17
(Europe/Sofia), `POST https://api.github.com/repos/stokovich/snf-reports/actions/workflows/build.yml/dispatches`
with body `{"ref":"main"}`. The token is a fine-grained one, `snf-reports-cron`: this repository only,
Actions read and write, no expiry. The `schedule` in the workflow stays as a backup.
GitHub retires API version `2022-11-28` (the `X-GitHub-Api-Version` header of the job) on 10.03.2028 - change it before then.
