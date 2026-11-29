"""ZFS scrub tasks -> /etc/periodic.conf and /etc/cron.d/tn2fbsd.

TrueNAS starts each scrub task from cron on its own schedule and scrubs the pool
when the last scrub is at least threshold minus 1 days old. Both variants use
FreeBSD's periodic(8) script 800.scrub-zfs:

- active: the daily periodic run scrubs a pool once its threshold is reached.
- commented out: cron runs 800.scrub-zfs at the TrueNAS schedule for one pool,
  passed in scrub_zfs_pools; periodic.conf only enables the script when that
  variable is set.
"""
import re
import shlex

from ..text import text
from .cron import CRON_D_PATH

_SCRUB_SCRIPT = "/etc/periodic/daily/800.scrub-zfs"


def _threshold_variable(pool):
    # 800.scrub-zfs maps ".:-" in the pool name to "_" for the variable name.
    return f'daily_scrub_zfs_{re.sub(r"[.:-]", "_", pool)}_threshold'


def _tasks(db):
    """(pool name, storage_scrub row) for each enabled scrub task."""
    scrubs = db.all("storage_scrub", where="scrub_enabled=1", order="id")
    volumes = {v["id"]: v["vol_name"] for v in db.all("storage_volume")}
    return [(volumes[s["scrub_volume_id"]], s) for s in scrubs if s["scrub_volume_id"] in volumes]


def migration_section(db):
    """MIGRATION.md section on the two scrub variants, empty without scrub tasks."""
    if not _tasks(db):
        return []
    return ["## ZFS scrub", "", text("scrub", "variants", path=f"/{CRON_D_PATH}")]


def generate(ctx):
    tasks = _tasks(ctx.db)
    if not tasks:
        return

    pools = " ".join(pool for pool, _scrub in tasks)
    daily = [
        "# Scrub in the daily periodic(8) run once the threshold is reached.",
        'daily_scrub_zfs_enable="YES"',
        f'daily_scrub_zfs_pools="{pools}"',
    ]
    daily += [f'{_threshold_variable(pool)}="{s["scrub_threshold"]}"' for pool, s in tasks]

    # 800.scrub-zfs skips a pool when fewer than threshold days have passed,
    # TrueNAS when fewer than threshold minus 1 days have passed.
    scheduled = [
        f"# Scrub at the original TrueNAS schedule from /{CRON_D_PATH}.",
        '#daily_scrub_zfs_enable="${scrub_zfs_pools:+YES}"',
        '#daily_scrub_zfs_pools="${scrub_zfs_pools}"',
    ]
    scheduled += [
        f'#{_threshold_variable(pool)}="{max(s["scrub_threshold"] - 1, 0)}"' for pool, s in tasks
    ]
    ctx.out.write("etc/periodic.conf", "\n".join(daily + [""] + scheduled))

    cron = ["# ZFS scrub tasks, see /etc/periodic.conf."]
    for pool, scrub in tasks:
        schedule = [
            scrub["scrub_minute"],
            scrub["scrub_hour"],
            scrub["scrub_daymonth"],
            scrub["scrub_month"],
            scrub["scrub_dayweek"],
        ]
        cron.append(
            "#" + " ".join(schedule)
            + f" root scrub_zfs_pools={shlex.quote(pool)} {_SCRUB_SCRIPT} > /dev/null 2> /dev/null"
        )
    ctx.extra_cron += cron
