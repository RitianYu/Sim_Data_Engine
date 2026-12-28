"use strict";

const el = id => document.getElementById(id);
const nav = document.querySelector("nav");
const modes = {
  assets: ["两版都由 Isaac Sim 渲染。观察苹果表皮、梨的轮廓、两只碗的深度和金属反射。", "自建资产 · Isaac Sim", "/self/initial/", "NVIDIA 替换 · Isaac Sim", "/nvidia/initial/"],
  renderer: ["保持自建资产、初始姿态和相机一致。可对照窗光、木纹、暗部和双臂细节。", "Blender · Cycles", "/cycles/", "Isaac Sim · RTX Path Tracing", "/self/initial/"],
  settled: ["对照各自经过 6 秒重力与接触后的状态。水果的位置变化也会影响画面。", "自建资产 · 6 秒后", "/self/settled/", "NVIDIA 替换 · 6 秒后", "/nvidia/settled/"]
};

function row(id, fields) {
  const tr = document.createElement("tr");
  for (const value of fields) {
    const td = document.createElement("td");
    td.append(value);
    tr.append(td);
  }
  el(id).append(tr);
}

function tables(data) {
  const grams = kg => (kg * 1000).toFixed(1) + " g";
  for (const [id,name] of Object.entries({apple:"苹果",pear:"梨",spun_steel_200:"单只钢碗"})) {
    const {registration:r, mass, source} = data.assets[id];
    const link = document.createElement("a");
    link.href = source;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = name;
    row("masses", [link, r.scale.toFixed(3) + "×", grams(r.original_mass_kg), grams(mass)]);
  }
  for (const [id,name] of Object.entries({apple:"苹果",pear:"梨",fruit_bowl:"装水果的碗",empty_bowl:"空碗",cola:"可乐瓶"})) {
    row("motion", [name,...data.results.map(r => (r.objects[id].peak_displacement_m * 1000).toFixed(2))]);
  }
}

function layout(wipe) {
  el("pair").classList.toggle("wipe", wipe);
  el("range").hidden = !wipe;
  el("side").setAttribute("aria-pressed", !wipe);
  el("wipe").setAttribute("aria-pressed", wipe);
}

function mount({titles, views}) {
  function update() {
    const [m, v] = location.hash.slice(1).split("/");
    const mode = Object.hasOwn(modes,m) ? m : "assets";
    const key = Object.hasOwn(titles,v) ? v : "review_detail";
    const [intro, a, pathA, b, pathB] = modes[mode];
    el("intro").textContent = intro;
    const view = views[key];
    el("size").textContent = view.size_wh.join(" × ");
    el("note").textContent = mode === "renderer" ?
      "左图为 Cycles " + view.spp_limit + " spp 上限，右图为 RTX PT 16 spp。灯光和材质按各自引擎转换。" :
      "左右均使用 RTX PT 16 spp 和相同的光照、相机与曝光。选择「拖动对比」查看局部变化。";
    for (const id of Object.keys(modes)) {
      el(id).setAttribute("aria-pressed", mode === id);
      el(id).onclick = () => { location.hash = id + "/" + key; };
    }
    nav.replaceChildren();
    for (const [id,label] of Object.entries(titles)) {
      const link = document.createElement("a");
      link.href = "#" + mode + "/" + id;
      link.textContent = label;
      link.setAttribute("aria-current", key === id);
      nav.append(link);
    }
    for (const [image, link, label, prefix] of [["left","linkA",a,pathA], ["right","linkB",b,pathB]]) {
      const src = prefix + key + ".png";
      el(link).href = src;
      el(link).textContent = label + " ↗";
      el(image).alt = titles[key] + " · " + label;
      el(image).style.aspectRatio = view.size_wh.join("/");
      el(image).onerror = () => { el("note").textContent = label + " 加载失败，请检查转发连接。"; };
      el(image).src = src;
    }
  }
  el("range").oninput = e => el("pair").style.setProperty("--x", e.target.value / 10 + "%");
  el("wipe").onclick = () => layout(true);
  el("side").onclick = () => layout(false);
  window.addEventListener("hashchange", update);
  layout(false);
  update();
}

fetch("/comparison.json")
  .then(r => { if (!r.ok) throw Error(r.status); return r.json(); })
  .then(data => { tables(data); mount(data); })
  .catch(e => { el("intro").textContent = "无法读取对照数据 · " + e.message; });
