"use strict";
const el = id => document.getElementById(id);
const nav = document.querySelector("nav");
const description = {
  review_context: "客厅全景中，右臂会遮住部分苹果。切到双碗近景可看清碗内的水果。",
  review_room: "留意墙面和沙发上的窗光，再看碗沿与桌面的反射。",
  review_layout: "俯视图可核对物体位置。两组保留了相同的桌面布局和起始关节角。",
  review_oblique: "从侧面看木面光泽、桌边厚度、可乐瓶和沙发的空间关系。",
  review_detail: "留意钢碗内壁的拉丝、果皮斑点和桌面的局部磨痕。",
  cam_head: "头部视角可同时看到左侧空碗和右侧水果碗。",
  cam_left_wrist: "左腕视野只覆盖部分空碗和木桌，背景对它的影响主要来自反射光。",
  cam_right_wrist: "右腕朝向苹果和梨。比较果皮细节、碗沿高光和夹爪阴影。"
};
function mode(wipe) {
  el("pair").classList.toggle("wipe",wipe);
  el("slide").hidden = !wipe;
  el("side").setAttribute("aria-pressed",String(!wipe));
  el("wipe").setAttribute("aria-pressed",String(wipe));
}
el("side").onclick = () => mode(false);
el("wipe").onclick = () => mode(true);
el("slide").oninput = e => el("pair").style.setProperty("--split",e.target.value/10+"%");

async function main() {
  const response=await fetch("/comparison.json");
  if(!response.ok) throw Error("comparison manifest");
  const data=await response.json();
  const keys=Object.keys(description).filter(key=>Object.hasOwn(data.titles,key));
  el("runs").textContent=data.runs.join("   /   ");
  el("prompt").textContent=data.prompt;
  const url=new URL(data.reference.source);
  if(url.origin==="https://unsplash.com") el("credit").href=url.href;
  for(const key of keys){
    const link=document.createElement("a");
    link.href="#"+key;
    link.textContent=data.titles[key];
    nav.append(link);
  }
  let selected;
  function display(){
    const key=keys.includes(location.hash.slice(1))?location.hash.slice(1):"review_context";
    if(selected===key)return;
    selected=key;
    for(const link of nav.children)link.setAttribute("aria-current",String(link.hash==="#"+key));
    const cfg=data.settings.images[key];
    el("stat").textContent=cfg.size_wh.join(" × ")+"　/　≤ "+cfg.spp_limit+" spp";
    el("hint").textContent=description[key];
    for(const tag of ["A","B"]){
      const image=el(tag.toLowerCase());
      image.style.aspectRatio=cfg.size_wh.join("/");
      image.alt=tag+" · "+data.titles[key];
      image.onerror=()=>{el("hint").textContent="图像读取失败，请检查端口转发后刷新。";};
      image.src=el("open"+tag).href="/"+tag+"/"+key+".png";
    }
  }
  addEventListener("hashchange",display);
  display();
  mode(matchMedia("(max-width: 760px)").matches);
}
main().catch(()=>{el("hint").textContent="无法读取对照信息，请检查与 Real2Sim 的连接。";});
