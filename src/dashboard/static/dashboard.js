'use strict';
const filters = document.querySelector('.filters');
filters.addEventListener('change', () => filters.requestSubmit());
for (const row of document.querySelectorAll('.directory tr:has(a)')) {
  row.addEventListener('click', event => {
    if (!event.target.closest('a') && !window.getSelection().toString()) row.querySelector('a').click();
  });
}

if (document.body.dataset.mode === 'local') {
  // Revalidation checks deadlines without extending an unattended session.
  let timer;
  async function recheck() {
    clearTimeout(timer);
    try {
      const response = await fetch('/auth/session', {cache:'no-store'});
      if (!response.ok) throw Error();
      const {remaining} = await response.json();
      timer = setTimeout(recheck, Math.max(1000, remaining*1000));
    } catch {
      document.body.hidden=true;
      location.replace('/');
    }
  }
  window.addEventListener('pageshow',recheck);
  window.addEventListener('focus',recheck);
  document.addEventListener('visibilitychange',()=>{ if(!document.hidden) recheck(); });
  window.addEventListener('storage',event=>{ if(event.key==='finance-logout') recheck(); });
  document.querySelector('header form').addEventListener('submit',async event=>{
    event.preventDefault();
    const res = await fetch('/auth/logout',{method:'POST',body:new URLSearchParams(new FormData(event.target))}).catch(()=>null);
    if(!res?.ok){ window.alert('Could not confirm sign-out. Please try again.');return; }
    document.body.hidden=true;
    try {localStorage.setItem('finance-logout',String(Date.now()));} catch {}
    location.replace('/');
  });
}

const chart = document.getElementById('growth');
if (chart) {
  const data = JSON.parse(chart.dataset.series);
  const last=data.length-1;
  const money=new Intl.NumberFormat('en-CA',{style:'currency',currency:'CAD'});
  const label=new Intl.NumberFormat('en-CA',{style:'currency',currency:'CAD',notation:'compact',maximumFractionDigits:2});
  let selected=last;
  function draw(){
    const width=chart.clientWidth, height=chart.clientHeight;
    if(!width)return;
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('aria-hidden','true');
    const add=(tag,attrs,caption)=>{
      const node=document.createElementNS(svg.namespaceURI,tag);
      for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
      if(caption)node.textContent=caption;
      svg.append(node);
      return node;
    };
    const values=data.flatMap(p=>[+p.value,+p.net]);
    const min=Math.min(...values),max=Math.max(...values);
    const raw=Math.max((max-min)/4,0.01);
    const unit=10**Math.floor(Math.log10(raw));
    const step=[1,2,2.5,5,10].map(n=>n*unit).reduce((a,b)=>Math.abs(raw-a)<Math.abs(raw-b)?a:b);
    const bottom=Math.floor(min/step)*step,top=Math.max(bottom+step,Math.ceil(max/step)*step);
    const ticks=[];
    for(let i=0;i<=Math.round((top-bottom)/step);i++)ticks.push(bottom+i*step);
    const labels=ticks.map(v=>label.format(v));
    const axis=new Set(labels).size===labels.length?labels:ticks.map(v=>money.format(v));
    const left=Math.max(...axis.map(t=>t.length))*8+10,span=width-left-22;
    const x=i=>left+span*(last?i/last:0.5);
    const y=v=>height-32-(height-52)*(v-bottom)/(top-bottom);
    ticks.forEach((v,i)=>{
      add('line',{x1:left,x2:width-6,y1:y(v),y2:y(v),stroke:'#dbe3e2'});
      add('text',{x:left-8,y:y(v)+4,'text-anchor':'end'},axis[i]);
    });
    for(const [key,color] of [['value','#006d61'],['net','#5265a0']]){
      add('polyline',{points:data.map((p,i)=>x(i)+','+y(p[key])).join(' '),fill:'none',stroke:color,
        'stroke-width':key==='value'?3:2,'stroke-dasharray':key==='net'?'6 5':'none'});
      data.forEach((p,i)=>add('circle',{cx:x(i),cy:y(p[key]),r:3,fill:color}));
    }
    const stride=Math.max(1,Math.ceil(48*last/span));
    data.forEach((p,i)=>{
      if(i===last||(i%stride===0 && x(last)-x(i)>=44))
        add('text',{x:x(i),y:height-8,'text-anchor':'middle'},p.year);
    });
    const cursor=add('line',{y1:8,y2:height-32,stroke:'#526970','stroke-dasharray':'3 4'});
    const dot=add('circle',{r:5,fill:'#006d61',stroke:'white','stroke-width':2});
    function inspect(index){
      selected=Math.max(0,Math.min(last,index));
      const point=data[selected];
      cursor.setAttribute('x1',x(selected));
      cursor.setAttribute('x2',x(selected));
      dot.setAttribute('cx',x(selected));
      dot.setAttribute('cy',y(point.value));
      const read='Dec 31, '+point.year+' · '+money.format(point.value)+' value · '+money.format(point.net)+' contributed';
      document.getElementById('reading').textContent=read;
      chart.setAttribute('aria-valuenow',selected);
      chart.setAttribute('aria-valuetext',read);
    }
    chart.onpointerdown=chart.onpointermove=e=>inspect(Math.round(last*(e.clientX-chart.getBoundingClientRect().left-left)/span));
    chart.onpointerleave=e=>{if(e.pointerType==='mouse')inspect(last)};
    chart.onkeydown=e=>{
      const target={Home:0,End:last,ArrowLeft:selected-1,ArrowRight:selected+1,ArrowUp:selected+1,ArrowDown:selected-1}[e.key];
      if(target!==undefined){e.preventDefault();inspect(target)}
    };
    chart.replaceChildren(svg);
    inspect(selected);
  }
  new ResizeObserver(draw).observe(chart);
}
