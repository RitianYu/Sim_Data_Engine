const $=s=>document.getElementById(s);
const shots={1500:'静置后',2650:'闭爪',2840:'抬升'},cams={cam_head:'头部',cam_left_wrist:'左腕',cam_right_wrist:'右腕'};
let series,key,shot='2840',cam='cam_head',trace,timer;
function menu(name,choices,active,change){
 const p=$(name); p.replaceChildren();
 for(const [k,v] of Object.entries(choices)){
 const b=document.createElement('button');b.textContent=v;b.className=k===active?'active':'';b.onclick=()=>change(k);p.append(b)}
}
function seek(i){$('tick').value=i;const j=Number($('tick').value);
 $('t').textContent=j+' / '+trace.actions.length+'　'+(j*.04).toFixed(2)+' s';
 $('command').textContent=j?JSON.stringify(trace.actions[j-1].action,null,2):'静置结束';
 $('values').innerHTML=['real','dojo'].map(n=>'<tr><td>'+(n==='real'?'Real2Sim':'RoboDojo')+'</td>'+trace[n][j].map(v=>'<td>'+v.toFixed(3)+'</td>').join('')+'</tr>').join('');
 const c=$('plot'),ctx=c.getContext('2d'),z=trace.real.map(a=>a[4]),min=Math.min(...z),span=Math.max(10,Math.max(...z)-min);
 ctx.clearRect(0,0,c.width,c.height);
 for(const side of ['real','dojo']){ctx.beginPath();ctx.lineWidth=side==='real'?4:2;ctx.strokeStyle=side==='real'?'#187b64':'#f9a24f';
 trace[side].forEach((a,n)=>ctx.lineTo(n*c.width/(z.length-1),80-(a[4]-min)/span*70));ctx.stroke()}
 ctx.fillStyle='#132e36';ctx.fillRect(j*c.width/(z.length-1),0,2,90)
}
function stop(){clearInterval(timer);timer=null;$('play').textContent='播放'}
function display(){
 const r=series[key],s=r.measurements.real;
 menu('shots',shots,shot,x=>{stop();shot=x;display();seek((x-1500)/10)});
 menu('cams',cams,cam,x=>{cam=x;display()});
 for(const [target,id] of [['real','a'],['dojo','b']]){$(id).href=$(target).src='/'+key+'/'+target+'/'+shot+'-'+cam+'.png'}
 $('metrics').textContent=(r.static?'静置通过':'静置未通过')+'　·　最大位移 '+r.peak_mm.toFixed(2)+' mm　·　'+(r.side==='left'?'左臂':'右臂')+'操作　·　苹果最大抬升 '+s.apple_lift_mm.toFixed(1)+' mm';
 $('details').textContent='两边共用 '+r.actions+' 条动作　/　最大 TCP 位置差 '+(1000*r.errors.tcp_m).toFixed(5)+' mm　/　双指同时接触苹果 '+s.both_fingers_steps+' 步　/　接触记录'+(r.errors.contacts_equal?'一致':'存在差异');
 history.replaceState(null,'','#'+key+'/'+shot+'/'+cam)
}
async function select(k){
 stop();key=k;const row=series[key];
 const file=await (await fetch('/'+k+'.json')).json();if(key!==k)return;trace=file;
 $('tick').max=trace.actions.length;
 menu('case',Object.fromEntries(Object.keys(series).filter(x=>!x.includes('-')).sort().map(x=>[x,x.toUpperCase()])),row.key,select);
 $('variant').replaceChildren();
 for(const x of [row.key,row.key+'-original'])if(series[x])$('variant').add(new Option(x.includes('-')?'原始布局 · 横瓶超限':series[row.key+'-original']?'修订布局 · 仅调整横瓶':'原始布局',x));
 $('variant').value=key;display();seek((shot-1500)/10)
}
$('variant').onchange=e=>select(e.target.value);
$('tick').oninput=e=>seek(e.target.value);
$('prev').onclick=()=>seek(+$('tick').value-1);
$('next').onclick=()=>seek(+$('tick').value+1);
$('play').onclick=()=>{if(timer)return stop();if(+$('tick').value>=trace.actions.length)seek(0);$('play').textContent='暂停';timer=setInterval(()=>{seek(+$('tick').value+1);if(+$('tick').value>=trace.actions.length)stop()},80)};
fetch('/data.json').then(r=>r.json()).then(s=>{series=s;const [k,j,c]=location.hash.slice(1).split('/');if(Object.hasOwn(shots,j))shot=j;if(Object.hasOwn(cams,c))cam=c;return select(Object.hasOwn(s,k)?k:Object.keys(series).sort()[0])}).catch(err=>{$('metrics').textContent=String(err)});
