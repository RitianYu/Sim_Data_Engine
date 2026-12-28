"""Search before authoring, acquire selected assets, recheck without network access."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
import re
from pathlib import Path

from real2sim.assets import cache, factory, sources
from real2sim.engine import read, write
from real2sim.schemas.scene import check

from . import realism

MODELS = {"polyhaven", "gso", "nvidia", "supports"}
MATERIALS = {"polyhaven-pbr", "ambientcg"}
CHOICE = dict(model=None, material=None, reason="", skip_models="", skip_pbr="")


def terms(needs):
    check(isinstance(needs, dict) and needs, "Provide objects and supports to search")
    materials = set()
    for subject, query in needs.items():
        check(re.fullmatch(r"(object|support|decor)/[A-Za-z_]\w*", subject), "Bad subject " + subject)
        check(isinstance(query, dict) and set(query) == {"model", "material"}
              and isinstance(query["model"], list) and query["model"], "Specify model terms and material")
        for term in [*query["model"], query["material"]]:
            check(isinstance(term, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}", term)
                  and term == term.strip(), "Use short public English asset keywords")
        materials.add(query["material"])
    return materials


def online(pair):
    provider, url = pair
    try:
        rows = list(sources.records(provider, sources.api(url)))
        return dict(url=url, status="ok", count=len(rows)), [
            dict(r, provider=provider.split(":")[0]) for r in rows
        ]
    except (HTTPException, OSError, ValueError, TypeError, KeyError) as exc:
        return dict(url=url, status="error", error=str(exc)[:220]), []


def candidate_id(row):
    return row["provider"] + ":" + row["id"]


def rank(row):
    if row.get("verified"):
        return 0
    return 2 if row["provider"] == "nvidia" else 1


def words(text):
    return set(re.findall("[a-z0-9]+", text.lower()))


def matches(rows, queries):
    ranked = []
    for row in rows:
        identity = words(row["id"] + " " + row["name"])
        tokens = identity | words(" ".join(row.get("tags", [])))
        hits = [words(q) for q in queries if words(q) <= tokens]
        if hits:
            score = max((int(q <= identity), len(q)) for q in hits)
            ranked.append((rank(row), -score[0], -score[1], candidate_id(row)))
    return [key for *_, key in sorted(ranked)[:6]]


def search(path, output):
    needs = read(path)
    requests = dict(sources.catalogs(terms(needs)))
    output.mkdir(parents=True, exist_ok=False)
    inventory = list(cache.inventory())
    pools = {"library": inventory}
    log = {"library": dict(status="ok", count=len(inventory))}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for provider, (status, rows) in zip(requests, pool.map(online, requests.items()), strict=True):
            pools[provider], log[provider] = rows, status
    catalog = {}
    for rows in pools.values():
        for row in rows:
            catalog.setdefault(candidate_id(row), row)
    results, selected = {}, set()
    for name, query in needs.items():
        options = {}
        for provider, rows in pools.items():
            if provider.startswith("ambientcg:") and provider != "ambientcg:" + query["material"]:
                continue
            keys = []
            for group, keywords in [(MODELS, query["model"]), (MATERIALS, [query["material"]])]:
                subset = [r for r in rows if r["provider"] in group]
                if provider.startswith("ambientcg:"):
                    keys.extend(candidate_id(r) for r in subset[:6])
                else:
                    keys.extend(matches(subset, keywords))
            if not name.startswith("support/"):
                keys = [k for k in keys if not k.startswith("supports:")]
            options[provider] = keys
            selected.update(keys)
        results[name] = options
    report = dict(searched_at=datetime.now(timezone.utc).isoformat(), needs=needs,
                  providers=log, matches=results, candidates={k: catalog[k] for k in sorted(selected)})
    write(output / "search.json", report)
    write(output / "choices.json", dict.fromkeys(needs, CHOICE))
    return dict(directory=str(output), providers=log, matches=results)


def decisions(report, choices):
    """Reject missing sources, unrelated substitutions and unexplained fallback."""
    check(realism.text(report.get("searched_at")), "Missing asset search timestamp")
    needs, log = report["needs"], report["providers"]
    requests = dict(sources.catalogs(terms(needs)))
    check(set(needs) == set(choices) == set(report["matches"]), "Missing asset decision")
    check(log["library"]["status"] == "ok" and set(log) == {"library", *requests},
          "Incomplete search history")
    for key, url in requests.items():
        check(log[key]["url"] == url and log[key]["status"] in ("ok", "error"),
              "Invalid provider evidence")
    check(any(log[k]["status"] == "ok" and log[k]["count"] > 0 for k in ("polyhaven", "gso")),
          "No online model catalog available. Retry instead of claiming no matches.")
    selected = {}
    for name, choice in choices.items():
        check(set(choice) == set(CHOICE) and realism.text(choice["reason"]), "Explain choice for " + name)
        groups = report["matches"][name]
        ambient = "ambientcg:" + needs[name]["material"]
        check(set(groups) == {"library", "gso", "polyhaven", "nvidia", "polyhaven-pbr", ambient},
              "Missing search results for " + name)
        candidates = {}
        for source, ids in groups.items():
            check(not ids or log[source]["status"] == "ok", "Unavailable search results")
            for key in ids:
                row = report["candidates"][key]
                check(candidate_id(row) == key and (source == "library" or
                      source.split(":")[0] == row["provider"]), "Wrong candidate origin")
                candidates[key] = row
        for kind, allowed in (("model", MODELS), ("material", MATERIALS)):
            key = choice[kind]
            if key is None:
                continue
            check(key in candidates and candidates[key]["provider"] in allowed, "Unmatched " + kind)
            row = candidates[key]
            check(realism.text(row["source"]) and realism.text(row["license"]), "Missing attribution")
            check(not row.get("requires_kit_index"), "SimReady candidates require local Kit indexing")
            selected[key] = row
        model = choice["model"]
        if not model or any(rank(r) < rank(selected[model]) for r in candidates.values()
                            if r["provider"] in MODELS):
            check(realism.text(choice["skip_models"]), "Explain rejected models for " + name)
        if not model:
            check(any(log[k]["status"] == "ok" for k in ("polyhaven-pbr", ambient)),
                  "No online PBR search for " + name)
            if not choice["material"]:
                check(realism.text(choice["skip_pbr"]), "Explain rejected PBR maps for " + name)
    return selected


def acquire(directory, output, resolution):
    check(not output.exists(), "Use a fresh receipt")
    report, choices = read(directory / "search.json"), read(directory / "choices.json")
    selected = decisions(report, choices)
    packages = {}
    for key, row in selected.items():
        level = row.get("verified_resolution", resolution)
        folder, package = cache.package(row, level)
        packages[key] = dict(directory=str(folder), entry=package["entry"], files=package["files"],
                             maps=package.get("maps", []), resolution=level)
    receipt = dict(search=report, choices=choices, packages=packages)
    write(output, receipt)
    return dict(receipt=str(output), entries={k: str(Path(p["directory"]) / p["entry"])
                                             for k, p in packages.items()})


def bind(path, req, panels):
    """Bind exact input bytes and the decision per manipulating body and occupied surface."""
    receipt = read(path)
    selected = decisions(receipt["search"], receipt["choices"])
    subjects = set(realism.asset_subjects(req, panels))
    provided = set(receipt["choices"])
    check(subjects == {s for s in provided if not s.startswith("decor/")},
          "Asset subjects do not match objects and supports: " + str(sorted(subjects ^ provided)))
    check(set(selected) == set(receipt["packages"]), "Missing or extra selected assets")
    evidence = req["evidence"]
    evidence[str(path)] = dict(kind="asset_sourcing", sha256=factory.checksum(path))
    for key, item in receipt["packages"].items():
        row = selected[key]
        folder = Path(item["directory"])
        if row["provider"] in ("nvidia", "supports"):
            root, package = cache.package(row, item["resolution"])
            check(row["source"] == (str(root) if row["provider"] == "supports"
                                     else read(root / "registry.json")[row["id"]]["source"]),
                  "Changed library origin")
        else:
            root = cache.root() / "packages" / cache.key(row, item["resolution"])
            package = read(root / "package.json")
            check(all(package["asset"][k] == row[k] for k in ("provider", "id", "source", "license")),
                  "Mismatched provenance")
            evidence[str(root / "package.json")] = dict(kind="asset_package",
                                                       sha256=factory.checksum(root / "package.json"))
        check(root == folder and item["files"] == package["files"]
              and item["entry"] == package["entry"] and item["maps"] == package.get("maps", []),
              "Changed package manifest")
        cache.validate(folder, package)
        for file, sha in package["files"].items():
            evidence[str((folder / file).resolve())] = dict(kind="asset", sha256=sha)
    for name, choice in receipt["choices"].items():
        if name.startswith("object/") and (choice["model"] or choice["material"]):
            check(req["objects"][name.split("/")[1]].get("skin"), "Bind visual skin for " + name)
        if name.startswith("support/") and req["surface"] != "fixture":
            check(choice["model"] == "supports:" + req["surface"] and not choice["material"],
                  "Choose installed surface or author a fixture")
    return dict(receipt=str(path), subjects=sorted(subjects), packages=sorted(selected))


def register(run):
    from .workflow import verify

    summary = verify(run, require_baseline=True)["asset_sourcing"]
    check(summary, "Only baselines with sourcing evidence can register packages")
    return {"verified_packages": cache.promote(run, read(Path(summary["receipt"])))}
