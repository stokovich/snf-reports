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

## The hourly rebuild

GitHub runs the `schedule` of `.github/workflows/build.yml` late or not at all (25.11.2026: one run in five hours),
so the hourly rebuild is started from outside: cron-job.org, job "SNF reports - hourly build", every hour at :17
(Europe/Sofia), `POST https://api.github.com/repos/stokovich/snf-reports/actions/workflows/build.yml/dispatches`
with body `{"ref":"main"}`. The token is a fine-grained one, `snf-reports-cron`: this repository only,
Actions read and write, no expiry. The `schedule` in the workflow stays as a backup.
GitHub retires API version `2022-11-28` (the `X-GitHub-Api-Version` header of the job) on 10.03.2028 - change it before then.
