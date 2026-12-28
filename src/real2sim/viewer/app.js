"use strict";
const el=id=>document.getElementById(id);
const movie=el('movie'), seek=el('seek'), pics=el('pics');
const actions={lift:'抬升',transport:'搬运',release:'释放',finish:'完成'};
const signals={left_bowl:'左手推碗',right_pad0_tomato_A:'右指一夹住番茄',right_pad1_tomato_A:'右指二夹住番茄',tomato_A_bowl:'番茄接触碗'};
const fixed=(v,n=2)=>Number(v).toFixed(n);
async function start(){
 const d=await (await fetch('/state.json')).json();
 const last=d.t.length-1, fps=d.manifest.fps;
 let current=0, playing=false, generation=0, raf;
 el('description').textContent=d.description;
 el('result').textContent='物理校验通过　·　'+d.t.length+' 组同步观测　·　'+d.manifest.rgb_count+' 张原图';
 seek.max=last;
 function update(i){
  current=i;seek.value=i;
  el('clock').textContent=i+' / '+last+'　'+fixed(d.t[i])+' s';
  const rows=d.eef_base[i].map((a,k)=>'<tr><td>'+(k?'右':'左')+'</td>'+[...a.slice(0,3),d.gripper_width[i][k]].map(x=>'<td>'+fixed(1000*x,1)+'</td>').join('')+'</tr>');
  el('pose').innerHTML='<table><tr><th>mm</th><th>X</th><th>Y</th><th>Z</th><th>开度</th></tr>'+rows.join('')+'</table><p>'+d.eef_base[i].map((a,k)=>(k?'右　':'左　')+a.slice(3).map(x=>fixed(x,4)).join('　')).join('<br>')+'</p>';
  const active=d.contact_labels.filter((_,j)=>d.contact[i][j]).map(x=>signals[x]||x);
  el('contact').textContent='物理步 '+d.step[i]+'　·　'+(active.join('，')||'无任务接触');
  el('events').textContent=d.events.map(e=>(e.step<=d.step[i]?'✓ ':'○ ')+(actions[e.next_action]||e.next_action)).join('　');
  for(const b of el('marks').children)b.classList.toggle('on',+b.dataset.frame===i);
 }
 async function jump(i){
  playing=false;cancelAnimationFrame(raf);movie.pause();movie.hidden=true;pics.hidden=false;
  const ticket=++generation;
  el('play').textContent='播放';
  const frame=Math.max(0,Math.min(last,i));
  update(frame);
  pics.style.opacity=.5;
  const links=d.manifest.cameras.map((cam,j)=>{
   const link=document.createElement('a'), im=new Image();
   im.alt=cam+' · '+frame;link.target='_blank';
   link.href=im.src='/image/'+j+'/'+frame+'.png';link.append(im);return link;
  });
  await Promise.allSettled(links.map(link=>link.firstChild.decode()));
  if(generation===ticket){pics.replaceChildren(...links);pics.style.opacity=1}
 }
 function tick(){
  if(!playing)return;
  let i=Math.min(last,Math.floor(movie.currentTime*fps+.0001));
  if(i!==current)update(i);
  raf=requestAnimationFrame(tick);
 }
 el('prev').onclick=()=>jump(current-1);el('next').onclick=()=>jump(current+1);
 seek.oninput=()=>jump(+seek.value);
 document.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();jump(current+(e.key==='ArrowLeft'?-1:1))}};
 el('play').onclick=async()=>{
  if(playing)return jump(current);
  movie.currentTime=current===last?0:current/fps;
  playing=true;pics.hidden=true;movie.hidden=false;el('play').textContent='暂停';
  try{await movie.play();tick()}catch{jump(current)}
 };
 movie.onpause=()=>{if(playing&&movie.paused)jump(Math.floor(movie.currentTime*fps+.0001))};
 movie.onended=()=>jump(last);
 const markers=[['起点',0],...d.events.map(e=>[actions[e.next_action]||e.next_action,d.step.findIndex(s=>s>=e.step)])];
 for(const [title,i] of markers){
  const b=document.createElement('button');b.textContent=title+' · '+i;b.dataset.frame=i;b.onclick=()=>jump(i);el('marks').append(b);
 }
 jump(0);
}
start().catch(e=>el('result').textContent=e.message);
