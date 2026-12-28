const $=id=>document.getElementById(id);
const titles={walnut:'胡桃木长方桌',glass_round:'圆形玻璃茶几',marble_oval:'椭圆大理石桌',live_edge:'不规则原木桌',corner_desk:'L 形工作桌',split_level:'双层高低台'};
const cams={room:'房间',top:'俯视',cam_head:'头部',cam_left_wrist:'左腕',cam_right_wrist:'右腕'};
let doc,keys,view='room',left='walnut',right='split_level',pair=false;
function btn(id,title,on,cb){
 const b=document.createElement('button');b.textContent=title;
 if(on)b.className='on';b.onclick=cb;$(id).append(b)
}
function paint(){
 $('views').replaceChildren();$('grid').replaceChildren();$('modes').replaceChildren();
 for(let [k,v] of Object.entries(cams))btn('views',v,k===view,()=>{view=k;paint()});
 btn('modes','总览',!pair,()=>{pair=false;paint()});
 btn('modes','两两对照',pair,()=>{pair=true;paint()});
 $('grid').className=pair?'pair':'';
 (pair?[left,right]:keys).forEach((k,i)=>{
 const r=doc.results[k],f=document.createElement('figure'),link=document.createElement('a'),img=new Image();
 link.target='_blank';link.href=img.src='/'+k+'/'+view+'.png';img.alt=titles[k]+' · '+cams[view];link.append(img);f.append(link);
 const d=document.createElement('figcaption');
 d.innerHTML='<span class="badge">通过</span>';
 if(pair){
 const select=document.createElement('select');
 for(const id of keys)select.add(new Option(titles[id],id));select.value=k;
 select.onchange=()=>{if(i)right=select.value;else left=select.value;paint()};
 d.append(select)
 }else{const s=document.createElement('strong');s.textContent='0'+(i+1)+'　'+titles[k];d.append(s)}
 const line=document.createElement('div');
 line.textContent=(k==='walnut'?'桌装':'独立支架')+'　·　右臂可达　·　峰值位移 '+r.peak_mm.toFixed(2)+' mm';
 d.append(line);f.append(d);$('grid').append(f);
 });
 history.replaceState(null,'','#'+view+(pair?'/'+left+'/'+right:''));
}
fetch('/collection.json').then(r=>r.json()).then(data=>{
 doc=data;keys=doc.accepted;
 const [camera,a,b]=location.hash.slice(1).split('/');
 if(Object.hasOwn(cams,camera))view=camera;
 if(keys.includes(a)&&keys.includes(b)){left=a;right=b;pair=true}
 $('metrics').innerHTML=keys.map(k=>{
 const r=doc.results[k],c=r.cost;
 const cells=[titles[k],r.panels.map(x=>(100*x).toFixed(1)).join(' / '),r.pixels.apple,(100*r.min_support).toFixed(0)+'%',r.peak_mm.toFixed(2),doc.assets[k]?.build_s.toFixed(2)??'复用',(c.hold+c.probes).toFixed(1),c.render.toFixed(1),c.wall.toFixed(1)];
 return '<tr>'+cells.map(v=>'<td>'+v+'</td>').join('')+'</tr>'
 }).join('');
 $('summary').textContent='六张 H20 并行用时 '+doc.wall.toFixed(1)+' 秒。独立落地支架首次制作 '+doc.assets.x5_stand.build_s.toFixed(2)+' 秒，五个新场景共用。';
 paint()
}).catch(e=>{$('error').textContent=e.message})
