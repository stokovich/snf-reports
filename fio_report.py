"""SNF reports: the daily in/out of every member of the group, from FIO.

Per member and per base (site), per material, per day:
  out - what the production lines make,
  in  - what the production lines use,
  wf  - what the workforce consumes,
  net = out - in - wf  (> 0 surplus, < 0 deficit).

Production follows Refined PrUn (src/core/burn.ts): per line, the queued orders (not started) -
only the recurring ones when the member has any recurring order - and every order counts as
amount * capacity / (sum of the durations of those orders, in days).

Workforce: the needs FIO gives (UnitsPerInterval per day, tiers with population > 1 and capacity > 0,
as RP). A member who does not share workforce with the group (FIO answers 401) gets it calculated:
the workers the buildings of the base require x the needs per 100 workers of the tier.

python fio_report.py <out.json>
env: FIO_KEY (required), FIO_GROUP (default 84306218)
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

from sheet_members import members_from_sheet

API ="https://rest.fnar.net"
TIERS = [("Pioneers", "PIONEER"), ("Settlers", "SETTLER"), ("Technicians", "TECHNICIAN"),
         ("Engineers", "ENGINEER"), ("Scientists", "SCIENTIST")]
DAY_MS = 86400000.0


def get(path, key=None, tries=3):
    headers = {"accept": "application/json"}
    if key:
        headers["Authorization"] = key
    for i in range(tries):
        try:
            req = urllib.request.Request(API + path, headers=headers)
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                return e.code, None
            err = e.code
        except (urllib.error.URLError, TimeoutError) as e:
            err = str(e)
        time.sleep(3 * (i + 1))
    return err, None


def add(bucket, ticker, field, value):
    row = bucket.setdefault(ticker, {"in": 0.0, "out": 0.0, "wf": 0.0})
    row[field] += value


def incomplete_orders(lines):
    """The number of queued or running orders with no output of a positive amount - FIO in the middle of an update."""
    return sum(1 for l in (lines or []) for o in (l.get("Orders") or [])
               if not any((x.get("MaterialAmount") or 0) > 0 for x in (o.get("Outputs") or [])))


def queued_orders(lines):
    """[(line, orders)] - the orders the burn counts: per line the queued ones (not started), only the recurring ones
    when the member has any recurring order; lines with none are left out."""
    any_recurring = any(o.get("Recurring") for l in lines for o in (l.get("Orders") or []))
    res = []
    for line in lines:
        orders = [o for o in (line.get("Orders") or []) if not o.get("StartedEpochMs")]
        if any_recurring:
            orders = [o for o in orders if o.get("Recurring")]
        if orders:
            res.append((line, orders))
    return res


def production_buildings(lines, name_to_ticker=None):
    """{ticker: {building ticker}} - the buildings whose counted orders (queued_orders) take the material in or give it
    out; the building is the start of the recipe name ("SL:=>6xIDC" - SL), or for an order without one the line's
    Type through name_to_ticker (allbuildings Name -> Ticker). For the Technology filter of the page."""
    res = {}
    for line, orders in queued_orders(lines):
        for o in orders:
            bt = (o.get("StandardRecipeName") or "").split(":")[0].strip() or (name_to_ticker or {}).get(line.get("Type"))
            if not bt:
                continue
            for x in (o.get("Inputs") or []) + (o.get("Outputs") or []):
                if x.get("MaterialTicker"):
                    res.setdefault(x["MaterialTicker"], set()).add(bt)
    return res


def game_makers(buildings):
    """{ticker: {building ticker}} - the buildings whose recipes in the game give the material out (allbuildings
    Recipes; the extractors have no recipe output, so ores and gases are not here)."""
    res = {}
    for bt, b in buildings.items():
        for rec in b.get("Recipes") or []:
            for o in rec.get("Outputs") or []:
                if o.get("CommodityTicker"):
                    res.setdefault(o["CommodityTicker"], set()).add(bt)
    return res


def material_tech(bld_by_ticker, buildings, used=()):
    """{ticker: [expertise]} sorted - the expertise of those buildings (FIO allbuildings, e.g. METALLURGY); a building
    without one (CM, the habitats, the storages) adds nothing. A material of `used` that gets none so (only the
    workforce of the group uses it, e.g. PWO) gets the expertise of the buildings that make it in the game
    (Stokich, 10.12.2026: "те реално пак се произвеждат с определена технология")."""
    def ex_of(bts):
        return sorted({(buildings.get(b) or {}).get("Expertise") for b in bts} - {None, ""})
    res = {}
    for t, bts in bld_by_ticker.items():
        ex = ex_of(bts)
        if ex:
            res[t] = ex
    makers = None
    for t in used:
        if t not in res:
            makers = makers if makers is not None else game_makers(buildings)
            ex = ex_of(makers.get(t, ()))
            if ex:
                res[t] = ex
    return res


def production_burn(lines, sites):
    """{site_id: {ticker: {in, out}}} from FIO production lines."""
    res = {}
    for line, orders in queued_orders(lines):
        total_days = sum((o.get("DurationMs") or float("inf")) for o in orders) / DAY_MS
        cap = line.get("Capacity") or 0
        b = res.setdefault(line["SiteId"], {})
        for o in orders:
            for x in o.get("Outputs") or []:
                add(b, x["MaterialTicker"], "out", x["MaterialAmount"] * cap / total_days)
            for x in o.get("Inputs") or []:
                add(b, x["MaterialTicker"], "in", x["MaterialAmount"] * cap / total_days)
    return res


def workforce_real(wf_sites):
    res = {}
    for s in wf_sites:
        b = res.setdefault(s["SiteId"], {})
        for t in s.get("Workforces") or []:
            if (t.get("Population") or 0) <= 1 or (t.get("Capacity") or 0) == 0:
                continue
            for n in t.get("WorkforceNeeds") or []:
                add(b, n["MaterialTicker"], "wf", n.get("UnitsPerInterval") or 0.0)
    return res


def workforce_calc(sites, buildings, needs):
    """The workers the buildings require x needs per 100 workers per day."""
    res = {}
    for s in sites:
        req = {tier: 0 for _, tier in TIERS}
        for bl in s.get("Buildings") or []:
            spec = buildings.get(bl.get("BuildingTicker"))
            if not spec:
                continue
            for field, tier in TIERS:
                req[tier] += spec.get(field) or 0
        b = res.setdefault(s["SiteId"], {})
        for tier, n in req.items():
            if n <= 1:
                continue
            for ticker, per100 in needs.get(tier, {}).items():
                add(b, ticker, "wf", n * per100 / 100.0)
    return res


MOR_SYSTEM, HUB_SYSTEM = "OT-580", "TD-203"   # Moria Station and Hubur Station


def exchange_region(systems):
    """planet natural id (OT-580b) -> "HUB" or "MOR". HUB when the planet's system is fewer jumps from Hubur
    (TD-203) than from Moria (OT-580); every other planet - equal jumps, one the jump map does not reach or
    does not know - is MOR (Stokich, 28.11.2026). region.unread counts the ids that could not be read."""
    by_id = {s["SystemId"]: s for s in systems}
    by_nat = {s["NaturalId"]: s["SystemId"] for s in systems}
    for nat in (MOR_SYSTEM, HUB_SYSTEM):
        if nat not in by_nat:
            sys.exit(f"FIO systemstars has no {nat} - the exchange split cannot be made")

    def walk(start):
        dist, q, i = {start: 0}, [start], 0
        while i < len(q):
            c = q[i]; i += 1
            for con in by_id[c].get("Connections") or []:
                n = con.get("ConnectingId")
                if n in by_id and n not in dist:
                    dist[n] = dist[c] + 1
                    q.append(n)
        return dist
    mor, hub = walk(by_nat[MOR_SYSTEM]), walk(by_nat[HUB_SYSTEM])

    def region(planet_id):
        m = re.match(r"^([A-Z]{2}-\d{3})[a-z]$", (planet_id or "").strip())
        sid = by_nat.get(m.group(1)) if m else None
        if sid is None:
            region.unread += 1
        if sid in hub and (sid not in mor or hub[sid] < mor[sid]):
            return "HUB"
        return "MOR"
    region.unread = 0
    return region


def main():
    out_path = sys.argv[1]
    key = os.environ["FIO_KEY"]
    group = os.environ.get("FIO_GROUP", "84306218")

    st, grp = get(f"/auth/group/{group}", key)
    if st != 200 or not grp:
        sys.exit(f"group {group}: FIO answered {st}")
    # a failure of FIO (5xx, timeout) fails the build - the site keeps the previous data instead of showing
    # a member as "no access" for an hour; 401/403/404 is the member's own choice and is shown as such
    def need(path, key=None, allowed=(200,)):
        st, body = get(path, key)
        if st not in allowed:
            sys.exit(f"FIO answered {st} - the site keeps the previous build")
        return st, body
    _, bl = need("/building/allbuildings")
    _, mats = need("/material/allmaterials")
    _, systems = need("/systemstars")
    system_name = {s["NaturalId"]: s.get("Name") for s in (systems or [])}
    region_of = exchange_region(systems or [])
    buildings = {b["Ticker"]: b for b in (bl or [])}
    name_to_ticker = {b.get("Name"): b["Ticker"] for b in (bl or []) if b.get("Name")}

    def display_name(name):
        """An unnamed planet (FIO gives its natural id, e.g. OT-442a) in a named system is shown as the game
        shows it: "<system name> <letter>" (Gundabad a); in an unnamed system it stays OT-442a."""
        m = re.match(r"^([A-Z]{2}-\d{3})([a-z])$", name or "")
        if m and system_name.get(m.group(1)) and system_name[m.group(1)] != m.group(1):
            return system_name[m.group(1)] + " " + m.group(2)
        return name
    materials = {m["Ticker"]: {"name": m.get("Name"), "cat": m.get("CategoryName")} for m in (mats or [])}

    members, raw = [], {}
    for u in grp.get("GroupUsers") or []:
        name = u.get("GroupUserName")
        r = {}
        for ep in ("sites", "production", "workforce"):
            r[ep + "_status"], r[ep] = need(f"/{ep}/{name}", key, (200, 401, 403, 404))
        # FIO caught while the game is sending it a member's production gives orders without their outputs
        # (29.11.2026 09:46: STOKOVICH with the inputs and 2 outputs of 100) - every recipe has an output, so
        # such an answer is asked again; still incomplete - the build stops and the site keeps the previous one
        for i in range(3):
            if not incomplete_orders(r.get("production")):
                break
            time.sleep(20)
            r["production_status"], r["production"] = need(f"/production/{name}", key, (200, 401, 403, 404))
        else:
            sys.exit(f"FIO gives production orders without outputs for a member ({incomplete_orders(r['production'])})"
                     " - the site keeps the previous build")
        raw[name] = r

    # the needs per 100 workers of every tier, from whatever workforce the group shares; luxury = not essential
    needs, luxury = {}, set()
    for r in raw.values():
        for s in r.get("workforce") or []:
            for t in s.get("Workforces") or []:
                for n in t.get("WorkforceNeeds") or []:
                    needs.setdefault(t["WorkforceTypeName"], {})[n["MaterialTicker"]] = n.get("UnitsPerOneHundred") or 0.0
                    if not n.get("Essential"):
                        luxury.add(n["MaterialTicker"])

    data, regions = {}, {}
    bld = {}   # {ticker: {building ticker}} of the whole group - the Technology filter
    for name, r in raw.items():
        sites = r.get("sites") or []
        # FIO keeps the production lines and the workforce of bases the member no longer has (records
        # from 2022-2025 next to a /sites from today) - with a /sites, only its bases count
        if sites:
            live = {s["SiteId"] for s in sites}
            dropped = {rec.get("PlanetName") for ep in ("production", "workforce")
                       for rec in (r.get(ep) or []) if rec["SiteId"] not in live}
            for ep in ("production", "workforce"):
                if r.get(ep) is not None:
                    r[ep] = [rec for rec in r[ep] if rec["SiteId"] in live]
            r["dropped"] = sorted(x for x in dropped if x)
        # FIO's /sites can miss bases the production lines and the workforce still have - their names
        # come with those records too
        site_name, site_pid = {}, {}
        for rec in (r.get("production") or []) + (r.get("workforce") or []):
            site_name.setdefault(rec["SiteId"], rec.get("PlanetName") or rec.get("PlanetNaturalId"))
            site_pid.setdefault(rec["SiteId"], rec.get("PlanetNaturalId"))
        for s in sites:
            site_name[s["SiteId"]] = s.get("PlanetName") or s.get("PlanetIdentifier")
            site_pid[s["SiteId"]] = s.get("PlanetIdentifier") or site_pid.get(s["SiteId"])
        site_name = {k: display_name(v) for k, v in site_name.items()}
        regions[name] = {site_name[k]: region_of(site_pid.get(k)) for k in site_name}
        prod = production_burn(r.get("production") or [], sites) if r.get("production") is not None else {}
        for t, bts in production_buildings(r.get("production") or [], name_to_ticker).items():
            bld.setdefault(t, set()).update(bts)
        if r.get("workforce") is not None:
            wf, wf_src = workforce_real(r["workforce"]), "fio"
        elif sites and needs:
            wf, wf_src = workforce_calc(sites, buildings, needs), "calculated"
        else:
            wf, wf_src = {}, "none"
        per_site = {}
        for src in (prod, wf):
            for sid, b in src.items():
                ps = per_site.setdefault(site_name.get(sid, sid), {})
                for t, v in b.items():
                    for f, x in v.items():
                        if x:
                            add(ps, t, f, x)
        total = {}
        for ps in per_site.values():
            for t, v in ps.items():
                for f, x in v.items():
                    add(total, t, f, x)
        members.append({
            "name": name,
            "production": "fio" if r.get("production") is not None else f"no access ({r.get('production_status')})",
            "workforce": wf_src if wf_src != "none" else f"no access ({r.get('workforce_status')})",
            "bases": len(site_name),
            "old_bases_dropped": r.get("dropped") or [],
            "updated": max([l.get("Timestamp") or "" for l in (r.get("production") or [])] or [""]) or None,
        })
        data[name] = {"total": total, "sites": per_site}

    # members who do not share their data in FIO - from the corp's coordination sheet (planned numbers)
    sheet_id = os.environ.get("CORP_SHEET_ID")
    sheet_names = [n.strip() for n in os.environ.get("SHEET_MEMBERS", "").split(",") if n.strip()]
    sheet_names = [n for n in sheet_names if not (data.get(n.upper()) or {}).get("total")]
    if sheet_id and sheet_names:
        _, recipes = need("/recipes/allrecipes")
        try:
            from_sheet = members_from_sheet(sheet_id, sheet_names, recipes or [], buildings, needs, display_name)
        except Exception as e:   # the sheet is not reachable - the FIO members still get their report
            print(f"corp sheet: not read ({type(e).__name__})")
            from_sheet = {}
        for name, d in from_sheet.items():
            total = {}
            for b in d["sites"].values():
                for t, v in b.items():
                    for f, x in v.items():
                        if x:
                            add(total, t, f, x)
            members = [m for m in members if m["name"].lower() != name.lower()]
            data.pop(name.upper(), None)
            regions[name.upper()] = {b: region_of(pid) for b, pid in d["pids"].items()}
            members.append({"name": name.upper(), "production": "corp sheet", "workforce": "calculated",
                            "bases": d["bases"], "old_bases_dropped": [], "updated": None,
                            "unmatched": d["unmatched"]})
            data[name.upper()] = {"total": total, "sites": d["sites"]}
            for t, bts in (d.get("bld") or {}).items():
                bld.setdefault(t, set()).update(bts)
        print(f"corp sheet: {len(from_sheet)} members")

    def r(x):
        return round(x, 1) if abs(x) >= 1 else round(x, 3)

    def pack(bucket):
        """{ticker: [in, out, workforce]} per day - the page computes net = out - in - workforce."""
        return {t: [r(v["in"]), r(v["out"]), r(v["wf"])] for t, v in bucket.items()
                if abs(v["in"]) + abs(v["out"]) + abs(v["wf"]) > 0}

    used = sorted({t for d in data.values() for t in d["total"]})
    tech = material_tech(bld, buildings, used)
    out = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "group": group,
        "members": members,
        # [category, luxury, [expertise of the buildings in the group that take it in or give it out]]
        "materials": {t: [materials.get(t, {}).get("cat") or "", 1 if t in luxury else 0, tech.get(t, [])] for t in used},
        "total": {n: pack(d["total"]) for n, d in data.items()},
        "sites": {n: {s: pack(b) for s, b in d["sites"].items()} for n, d in data.items()},
        # the exchange of every base: "HUB" or "MOR" (see exchange_region); a base missing here is MOR
        "region": {n: {s: regions.get(n, {}).get(s, "MOR") for s in d["sites"]} for n, d in data.items()},
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    # the log of a public repo is public - counts only, no data
    hub = sum(v == "HUB" for m in out["region"].values() for v in m.values())
    # a base counted MOR only because its planet is not known (an id that cannot be read, a name with no id) -
    # not 0 means the split has broken (the sheet's last column, FIO's PlanetIdentifier)
    lost = region_of.unread + sum(s not in regions.get(n, {}) for n, d in data.items() for s in d["sites"])
    print(f"report: {len(members)} members, {len(used)} materials, {hub} bases at HUB, {lost} bases without a planet id, "
          f"{sum(1 for t in used if tech.get(t))} materials with a technology")


if __name__ == "__main__":
    main()
