"use strict";
const byId=id=>document.getElementById(id);
const make=(tag,content,cls)=>{
  const element=document.createElement(tag);
  if(content!==undefined)element.textContent=content;
  if(cls)element.className=cls;
  return element;
};
const titles={cam_head:"头部",top:"俯视布局",room:"客厅全景",cam_left_wrist:"左腕",cam_right_wrist:"右腕"};
const names={fruit_bowl:"水果碗",empty_bowl:"空碗",apple:"苹果",pear:"梨",blue_mug:"马克杯",cola:"可乐瓶",pencil_cup:"笔筒",rag:"抹布"};
const xy=o=>o.position_m.slice(0,2).map(t=>(t*100).toFixed(1)).join(", ");
const fmt=v=>v.toFixed(1);
const n2=n=>String(n).padStart(2,"0");

function show(data){
  const {accepted:keys,layouts,views}=data;
  const baseline=layouts.base;
  const label=key=>key==="base"?"原始基准":"布局 "+n2(keys.indexOf(key)+1);
  const imagePath=(k,v)=>"/"+k+"/"+v+".png";
  const nav=document.querySelector("nav");
  byId("title").textContent="客厅双碗 ｜ "+keys.length+" 个场景变体";
  byId("intro").textContent="将苹果移到空碗中　·　点击一张图，与原场景对照。";
  let current=keys[0];
  function picture(key,view) {
    const img=make("img");
    img.width=views[view][0];img.height=views[view][1];
    img.alt=label(key)+" · "+titles[view];
    img.src=imagePath(key,view);
    img.onerror=()=>{img.alt+=" · 图片暂时无法读取";};
    return img;
  }
  function stat(name,value) {
    const block=make("div");
    block.append(make("small",name),make("b",value));
    byId("stats").append(block);
  }
  function update(){
    const [section,kind]=location.hash.slice(1).split("/");
    const compare=keys.includes(section);
    if(compare)current=section;
    const view=Object.hasOwn(titles,kind)?kind:"cam_head";
    const i=keys.indexOf(current), k=layouts[current];
    const jump=offset=>{location.hash=keys[(i+offset+keys.length)%keys.length]+"/"+view;};
    byId("prev").onclick=()=>jump(-1);
    byId("next").onclick=()=>jump(1);
    byId("all").onclick=()=>{location.hash="all/"+view;};
    byId("compare").onclick=()=>jump(0);
    byId("all").setAttribute("aria-pressed",!compare);
    byId("compare").setAttribute("aria-pressed",compare);
    byId("number").textContent=n2(i+1)+" / "+n2(keys.length);
    byId("switch").hidden=!compare;
    byId("gallery").hidden=compare;
    byId("details").hidden=!compare;
    byId("pair").hidden=!compare;
    document.onkeydown=e=>{
      if(!compare||e.altKey||e.ctrlKey||e.metaKey)return;
      if(e.key==="ArrowLeft")jump(-1);
      if(e.key==="ArrowRight")jump(1);
      if(e.key==="Escape")byId("all").click();
    };
    for(const section of [nav,byId("gallery"),byId("pair"),byId("stats")])section.replaceChildren();
    for(const [id,title] of Object.entries(titles)){
      const a=make("a",title);
      a.href="#"+(compare?current:"all")+"/"+id;
      a.setAttribute("aria-current",view===id);
      nav.append(a);
    }
    if(!compare){
      for(const id of ["base",...keys]){
        const card=make("a",undefined,"tile");
        card.href=id==="base"?imagePath(id,view):"#"+id+"/"+view;
        if(id==="base"){card.target="_blank";card.rel="noopener";}
        card.setAttribute("aria-current",id===current);
        const caption=make("div",label(id));
        caption.append(make("small",id==="base"?"查看原图 ↗":"苹果 "+layouts[id].pixels.apple+" px"));
        card.append(picture(id,view),caption);
        byId("gallery").append(card);
      }
      stat("物理验收通过",keys.length+" 个变体");
      stat("每个场景静置","3,000 步");
      stat("头部图像苹果可见面积",Math.min(...keys.map(id=>layouts[id].pixels.apple))+" – "+Math.max(...keys.map(id=>layouts[id].pixels.apple))+" px");
      stat("输入",data.mode==="batch"?"随机种子 "+data.seed:"局部改造");
      return;
    }
    for(const id of ["base",current]){
      const a=make("a");
      a.target="_blank";a.rel="noopener";a.href=imagePath(id,view);
      const caption=make("div",label(id),"caption");
      caption.append(make("span",titles[view]+" · 原图 ↗"));
      a.append(caption,picture(id,view));
      byId("pair").append(a);
    }
    const shifts=["fruit_bowl","empty_bowl"].map(id=>100*Math.hypot(...k.instances[id].position_m.slice(0,2).map((x,j)=>x-baseline.instances[id].position_m[j])));
    stat("水果碗移动",fmt(shifts[0])+" cm");
    stat("空碗移动",fmt(shifts[1])+" cm");
    stat("苹果可见面积",k.pixels.apple+" px");
    stat("初态取放点可达",k.variation.ik.side==="left"?"左臂有解":"右臂有解");
    const rows=document.querySelector("tbody");rows.replaceChildren();
    for(const [id,label] of Object.entries(names)){
      const o=k.instances[id], tr=make("tr");
      const angle=k.variation.poses[id]||k.variation.poses[o.support];
      const yaw=angle[2]*180/Math.PI;
      for(const v of [label,xy(baseline.instances[id]),xy(o),fmt(((yaw%360)+540)%360-180)+"°"]) tr.append(make("td",v));
      rows.append(tr);
    }
    byId("visibility").textContent="头部视角可见面积 · "+Object.keys(data.limits).map(id=>names[id]+" "+k.pixels[id]+" px").join("，")+"。";
    const items=Object.values(k.objects);
    byId("motion").textContent="11 个动态物体最大位移 "+fmt(Math.max(...items.map(v=>v.peak_displacement_m))*1000)+" mm，末 100 步最低支撑接触率 "+fmt(100*Math.min(...items.map(v=>v.contact_fraction)))+"%。";
    byId("lighting").textContent="相对基准，日照 "+k.variation.look.sun.toFixed(2)+"×，室内补光 "+k.variation.look.fill.toFixed(2)+"×。";
    byId("location").textContent="场景文件　"+current+"/scene/ready.usdc";
  }
  window.addEventListener("hashchange",update);
  update();
}
fetch("/layouts.json").then(r=>{if(!r.ok)throw Error(r.status);return r.json();}).then(show).catch(e=>{byId("intro").textContent="场景加载失败 · "+e.message;});
