"""Local, read-only visual inspection. Never serves arbitrary paths or a training sample."""

from html import escape
from real2sim.engine import OUTPUT, read
from real2sim.visual import review_record
from .server import serve_routes

TITLES = {
    "review_room": "桌面与双臂",
    "review_context": "房间全景",
    "review_detail": "双碗近景",
    "review_layout": "俯视布局",
    "review_oblique": "斜侧视图",
    "cam_head": "头部",
    "cam_left_wrist": "左腕",
    "cam_right_wrist": "右腕",
}


def gallery(p, prior=None):
    root = p / "work/gallery.html"
    routes = {"/": root}
    spec = read(p / "scene_spec.json")
    title = escape(spec["base_scene_id"])
    html = [
        """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Real2Sim · Cycles</title>
    <style>
    *{box-sizing:border-box} body{background:#f7f5f0;color:#322e29;margin:0 auto;width:min(92vw,1300px);font:16px/1.55 system-ui}
    header{border-bottom:1px solid #c3b8aa;padding:32px 0 16px} small{letter-spacing:2px;color:#72513b;font-weight:600}
    h1{font:500 clamp(24px,4vw,50px) Georgia;margin:12px 0} p{max-width:950px}
    section{display:grid;grid-template-columns:repeat(2,1fr);gap:22px;margin-bottom:38px}
    figure{margin:0} img{display:block;width:100%;border-radius:5px} a{color:inherit;text-underline-offset:4px}
    figcaption{display:flex;justify-content:space-between;margin-top:7px;color:#685745;font-size:15px}
    #sensors{grid-template-columns:repeat(3,1fr)} h2{margin-top:30px;font-size:21px;font-weight:550}
    @media(max-width:720px){section,#sensors{grid-template-columns:1fr}}
    </style>""",
        f"<header><small>REAL2SIM　 /　 VISUAL　 ·　 BLENDER CYCLES</small><h1>{title}</h1>",
        f"<p>{escape(spec['instruction'])}</p><p>静态视觉检查　 ·　 点击图片查看原图　 ·　 未执行物理仿真</p></header>",
    ]

    def card(folder, name, first=False):
        image = folder / "preview" / (name + ".png")
        url = "/" + ("first/" if first else "") + name + ".png"
        routes[url] = image
        label = ("首轮 · " if first else "") + escape(TITLES.get(name, name))
        return f'<figure><a href="{url}"><img src="{url}" alt="{label}"></a><figcaption>{label}</figcaption></figure>'

    _, data = review_record(p)
    names = data["images"]
    html.append("<h2>01　场景设计</h2><section>")
    order = [
        "review_room",
        "review_detail",
        "review_context",
        "review_layout",
        "review_oblique",
    ]
    for name in order + sorted(set(names) - set(order)):
        if name.startswith("review_") and name in names:
            html.append(card(p, name))
    html.append('</section><h2>02　固定基座 · 三台相机</h2><section id="sensors">')
    html.extend(card(p, name) for name in names if name.startswith("cam_"))
    html.append("</section>")
    if prior:
        prior = prior.resolve(strict=True)
        if OUTPUT not in prior.parents or read(p / "request.json") != read(
            prior / "request.json"
        ):
            raise ValueError("Comparison requires a prior release of this request")
        decision, previous = review_record(prior)
        html.append(
            "<h2>03　首轮与本轮对照</h2><p>"
            + escape(decision["notes"])
            + "</p><section>"
        )
        for name in ("cam_head", "review_detail", "review_room"):
            if name in previous["images"] and name in names:
                html.extend([card(prior, name, True), card(p, name)])
        html.append("</section>")
    root.write_text("\n".join(html) + "</html>")
    return routes


def serve(p, port, prior):
    if (
        prior
        and "style_reference" in read(p / "scene_spec.json")
        and prior.resolve(strict=True).is_relative_to(OUTPUT)
        and not read(prior / "request.json").get("images")
    ):
        from .comparison import routes_for_pair

        routes = routes_for_pair(prior, p, TITLES)
    else:
        routes = gallery(p, prior)
    serve_routes(p, port, routes.get)
