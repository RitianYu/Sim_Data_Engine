"""Read-only online catalogs and bounded downloads of selected visual assets."""

import hashlib
import io
import json
import re
import tarfile
import zipfile
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from real2sim.schemas.scene import check
from real2sim.scenes.library import REVISION

PH = "https://api.polyhaven.com"
GSO = "https://storage.googleapis.com/kubric-public/assets/GSO"
ACG = "https://ambientcg.com"
NVIDIA = "https://huggingface.co/api/datasets/nvidia/simready-assets/tree/" + REVISION
HOSTS = {
    "api.polyhaven.com", "dl.polyhaven.org", "storage.googleapis.com",
    "ambientcg.com", "acg-download.struffelproductions.com", "huggingface.co",
}
LIMIT = 128 * 1024**2


def allowed(url):
    parts = urlsplit(url)
    check(parts.scheme == "https" and parts.netloc in HOSTS, "Unsupported asset host")
    return url


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        return super().redirect_request(req, fp, code, msg, headers, allowed(url))


def download(url, limit=LIMIT):
    req = Request(allowed(url), headers={"User-Agent": "Real2Sim-Research/1.0"})
    with build_opener(Redirect).open(req, timeout=15) as response:
        check(int(response.headers.get("Content-Length", 0)) <= limit, "Oversize asset")
        data = response.read(limit + 1)
        check(0 < len(data) <= limit, "Empty or oversize download")
        return data


def api(url):
    return json.loads(download(url, 16 * 1024**2))


def catalogs(materials):
    yield "polyhaven", PH + "/assets?t=models"
    yield "gso", GSO + "/GSO.json"
    yield "nvidia", NVIDIA
    yield "polyhaven-pbr", PH + "/assets?t=textures"
    for term in sorted(materials):
        yield "ambientcg:" + term, ACG + "/api/v2/full_json?" + urlencode(
            dict(type="Material", q=term, limit=25, include="downloadData")
        )


def records(provider, doc):
    """Return display metadata only. File URLs are resolved at acquisition time."""
    if provider.startswith("polyhaven"):
        for key, row in doc.items():
            yield dict(id=key, name=row["name"], tags=row.get("tags", []),
                       license="CC0-1.0", source="https://polyhaven.com/a/" + key,
                       authors=list(row.get("authors", {})), resolution=row.get("max_resolution"),
                       dimensions_mm=row.get("dimensions"), revision=row.get("files_hash"))
    elif provider == "gso":
        for key, row in doc["assets"].items():
            meta = row["metadata"]
            yield dict(id=key, name=meta.get("description") or key,
                       tags=[meta.get("category", "")], license=row["license"],
                       source=GSO + "/" + quote(key, safe="") + ".tar.gz",
                       authors=["Google Scanned Objects"], bounds_m=row["kwargs"]["bounds"])
    elif provider.startswith("ambientcg:"):
        for row in doc["foundAssets"]:
            key = row["assetId"]
            yield dict(id=key, name=row.get("displayName") or key, tags=row["tags"],
                       authors=["ambientCG"], source=ACG + "/a/" + key,
                       license="CC0-1.0", maps=row["maps"])
    elif provider == "nvidia":
        for row in doc:
            if row["type"] == "directory":
                key = row["path"]
                yield dict(id=key, name=key, license="CC-BY-4.0", revision=REVISION,
                           source="https://huggingface.co/datasets/nvidia/simready-assets/tree/"
                           + REVISION + "/" + key, requires_kit_index=True)


def save(folder, name, data):
    target = (folder / name).resolve()
    check(folder.resolve() in target.parents and not target.exists(), "Unsafe asset path")
    check(target.suffix.lower() in {
        ".bin", ".jpg", ".png", ".gltf", ".mtl", ".obj", ".json"
    }, "Unexpected payload type")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def polyhaven(folder, key, resolution, material):
    doc = api(PH + "/files/" + key)
    if material:
        files = {
            channel + ".jpg": doc[channel][resolution]["jpg"]
            for channel in ("Diffuse", "Rough", "nor_gl", "Metal", "AO", "Displacement")
            if channel in ("Diffuse", "Rough", "nor_gl") or "jpg" in doc.get(channel, {}).get(resolution, {})
        }
        entry = "Diffuse.jpg"
    else:
        entry = key + ".gltf"
        model = doc["gltf"][resolution]["gltf"]
        files = {entry: model, **model["include"]}
    check(sum(row["size"] for row in files.values()) <= LIMIT * 2, "Oversize package")
    for name, row in files.items():
        data = download(row["url"], min(LIMIT, row["size"]))
        check(len(data) == row["size"] and hashlib.md5(data, usedforsecurity=False).hexdigest()
              == row["md5"], "Poly Haven file mismatch")
        save(folder, name, data)
    if not material:
        model = json.loads((folder / entry).read_bytes())
        check(model["meshes"] and model["materials"], "Empty glTF")
        for item in model["buffers"] + model.get("images", []):
            if "uri" in item:
                check(item["uri"] in files, "Missing glTF dependency")
    return entry


def ambientcg(folder, key, resolution):
    stem = key + "_" + resolution.upper() + "-JPG"
    data = download(ACG + "/get?file=" + stem + ".zip")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for channel in ("Color", "Roughness", "NormalGL", "Metalness", "AmbientOcclusion",
                        "Displacement"):
            name = stem + "_" + channel + ".jpg"
            if name not in archive.namelist() and channel not in ("Color", "NormalGL", "Roughness"):
                continue
            check(archive.getinfo(name).file_size <= LIMIT, "Oversize map")
            save(folder, channel + ".jpg", archive.read(name))
    return "Color.jpg"


def scanned(folder, key):
    data = download(GSO + "/" + quote(key, safe="") + ".tar.gz")
    wanted = {"visual_geometry.obj", "visual_geometry.mtl", "texture.png", "data.json"}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for name in wanted:
            item = archive.getmember(name)
            check(item.isfile() and 0 < item.size <= LIMIT, "Invalid scan member")
            save(folder, name, archive.extractfile(item).read())
    return "visual_geometry.obj"


def fetch(folder, provider, key, resolution):
    """Never execute downloaded content or unpack an entire archive."""
    check(re.fullmatch(r"[A-Za-z0-9_.-]+", key) and key not in (".", ".."), "Invalid asset ID")
    check(resolution in ("1k", "2k", "4k"), "Choose a supported resolution")
    if provider in ("polyhaven", "polyhaven-pbr"):
        return polyhaven(folder, key, resolution, provider == "polyhaven-pbr")
    if provider == "ambientcg":
        return ambientcg(folder, key, resolution)
    if provider == "gso":
        return scanned(folder, key)
    raise ValueError("SimReady must be indexed before use. See docs/simready.md")
