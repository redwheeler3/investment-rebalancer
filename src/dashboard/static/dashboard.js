'use strict';
const filters = document.querySelector('.filters');
const bars = document.querySelector('.bars');
function activityPicker(apply) {
  const dialog = document.getElementById('typeDialog');
  const trigger = document.getElementById('kind');
  const chosen = document.getElementById('chosenTypes');
  const clear = document.getElementById('clearTypes');
  const submit = document.getElementById('applyTypes');
  const boxes = [...dialog.querySelectorAll('input')];
  const checked = () => boxes.filter(box => box.checked);
  function update() {
    const selection = checked();
    const count = (selection.length ? selection : boxes).reduce((n, box) =>
      n + Number(box.parentNode.querySelector('small').textContent), 0);
    clear.disabled = !selection.length;
    submit.textContent = 'Show ' + count.toLocaleString('en-CA') + (count === 1 ? ' entry' : ' entries');
    for (const box of boxes) box.disabled = !box.checked && box.parentNode.querySelector('small').textContent === '0';
  }
  function render() {
    const selection = checked();
    chosen.replaceChildren();
    trigger.setAttribute('aria-label', selection.length ? 'Activity types, ' + selection.length + ' selected' : 'Activity types, all activity');
    trigger.textContent = selection.length ? selection.length + (selection.length === 1 ? ' activity type' : ' activity types') : 'All activity';
    for (const box of selection) {
      const label = box.parentNode.querySelector('span').textContent;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label + ' ×';
      button.setAttribute('aria-label', 'Remove ' + label);
      button.onclick = () => { box.checked = false; apply(); };
      chosen.append(button);
    }
    if (selection.length > 1) {
      const reset = document.createElement('button');
      reset.type = 'button';
      reset.className = 'reset-types';
      reset.textContent = 'Clear types';
      reset.onclick = () => { boxes.forEach(box => box.checked = false); apply(); };
      chosen.append(reset);
    }
  }
  trigger.onclick = () => {
    for (const box of boxes) box.defaultChecked = box.checked;
    update();
    dialog.showModal();
  };
  dialog.onchange = update;
  dialog.setAttribute('closedby', 'any');
  clear.onclick = () => { boxes.forEach(box => box.checked = false); update(); };
  document.getElementById('cancelTypes').onclick = () => dialog.close();
  dialog.onclose = () => {
    for (const box of boxes) box.checked = box.defaultChecked;
    update();
  };
  submit.onclick = () => {
    for (const box of boxes) box.defaultChecked = box.checked;
    dialog.close();
    apply();
  };
  render();
  return render;
}

if (filters) {
  if (filters.classList.contains('activity-filters')) activityPicker(() => filters.requestSubmit());
  // Leave room below the controls even when the filtered result is empty.
  const key = 'filter-position-' + document.body.dataset.mode + location.pathname;
  try {
    const saved = sessionStorage.getItem(key);
    sessionStorage.removeItem(key);
    if (saved !== null && Number.isFinite(Number(saved))) {
      const y = scrollY + filters.getBoundingClientRect().top - Number(saved);
      document.body.style.minHeight = (innerHeight + y) + 'px';
      window.scrollTo(0, y);
    }
    filters.addEventListener('submit', () => {
      sessionStorage.setItem(key, filters.getBoundingClientRect().top);
    });
  } catch {
    // Filtering still works when the browser blocks tab storage.
  }
  filters.addEventListener('change', event => {
    if (event.target.type === 'checkbox') return;
    if (bars && event.target.name === 'year') {
      bars.querySelector(`a[data-year="${event.target.value}"]`).click();
    } else {
      filters.requestSubmit();
    }
  });
}
for (const row of document.querySelectorAll('.directory tr:has(a)')) {
  row.addEventListener('click', event => {
    if (!event.target.closest('a') && !window.getSelection().toString()) row.querySelector('a').click();
  });
}

if(bars){
  bars.addEventListener('click',event=>{
    const link=event.target.closest('a[data-year]');
    if(!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    const year=link.dataset.year;
    for(const bar of bars.children) {
      if(bar===link)bar.setAttribute('aria-current','true');
      else bar.removeAttribute('aria-current');
    }
    for(const card of document.querySelectorAll('.year'))card.hidden=card.dataset.year!==year;
    for(const row of document.querySelectorAll('tr[data-year]'))row.classList.toggle('selected',row.dataset.year===year);
    filters.elements.year.value=year;
    for(const anchor of document.querySelectorAll('nav a,.methods a')){
      const url=new URL(anchor.href);
      url.searchParams.set('year',year);
      anchor.href=url;
    }
    history.replaceState(null,'',link.href.split('#')[0]);
    const detail=document.getElementById('year-summary');
    if(detail.getBoundingClientRect().bottom>innerHeight)detail.scrollIntoView({block:'nearest'});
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

const holdings=document.querySelector('.holdings');
if(holdings){
  const body=holdings.tBodies[0];
  for(const button of holdings.querySelectorAll('th button')){
    button.onclick=()=>{
      const heading=button.closest('th'), column=heading.cellIndex;
      const previous=heading.getAttribute('aria-sort');
      const direction=previous ? (previous==='ascending'?-1:1) : (column?-1:1);
      for(const th of holdings.querySelectorAll('th'))th.removeAttribute('aria-sort');
      heading.setAttribute('aria-sort',direction===1?'ascending':'descending');
      const rows=Array.from(body.rows).sort((a,b)=>{
        const left=a.cells[column],right=b.cells[column];
        if(!column)return direction*left.textContent.localeCompare(right.textContent);
        if(!left.dataset.sort||!right.dataset.sort)return Number(!left.dataset.sort)-Number(!right.dataset.sort);
        return direction*(left.dataset.sort-right.dataset.sort);
      });
      body.append(...rows);
    };
  }
}

const chart = document.getElementById('growth');
if (chart) {
  const historyPoints = JSON.parse(chart.dataset.series);
  const latest=historyPoints.at(-1);
  const fullDate=new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
  const shortDate=new Intl.DateTimeFormat('en-US',{month:'short',day:'numeric',timeZone:'UTC'});
  let ytd=false;
  const dateText=p=>ytd&&p===data[0]?'Jan 1, '+latest.year+' opening':fullDate.format(Date.parse(p.date));
  let data=historyPoints, last=data.length-1, lifetime=true;
  const money=new Intl.NumberFormat('en-CA',{style:'currency',currency:'CAD'});
  const label=new Intl.NumberFormat('en-CA',{style:'currency',currency:'CAD',notation:'compact',maximumFractionDigits:2});
  let selected=last;
  const ranges=document.querySelector('.ranges');
  const dates=document.getElementById('custom-dates');
  const [from,to]=dates.querySelectorAll('select');
  const rangeKey='growth-range-'+document.body.dataset.mode;
  function setRange(range){
    lifetime=range==='0';
    dates.hidden=range!=='custom';
    for(const button of ranges.children)button.setAttribute('aria-pressed',button.dataset.length===range);
    for(const option of from.options)option.disabled=+option.value>=+to.value;
    for(const option of to.options)option.disabled=+option.value<=+from.value;
    ytd=range==='YTD';
    const start=ranges.querySelector('[aria-pressed=true]').dataset.start;
    let points;
    if(lifetime)points=historyPoints.filter(p=>p.annual||p===latest);
    else if(range==='custom')points=historyPoints.slice(+from.value,+to.value+1);
    else {
      const closed=/^\d+$/.test(range)&&start.endsWith('-12-31')&&!latest.annual;
      points=historyPoints.filter(p=>p.date>=start&&(!closed||p.year<latest.year));
    }
    const opening=points[0], offset=+opening.value-opening.net;
    data=lifetime?points:points.map(p=>({
      ...p, net:+p.net+offset, steps:p.steps.map(([day,net])=>[day,+net+offset])
    }));
    last=selected=data.length-1;
    chart.setAttribute('aria-valuemax',last);
    document.getElementById('series').textContent=lifetime?'Net contributions':(ytd?'Jan 1 balance':'Opening balance')+' + deposits − withdrawals';
    document.getElementById('chart-dates').textContent=lifetime?(latest.annual?'Year-end values':'Year-end values + YTD'):dateText(data[0])+' – '+dateText(data[last]);
    for(const id of ['period-low','period-high']){
      const box=document.getElementById(id);
      box.hidden=!ytd;
      if(ytd)box.querySelector('strong').textContent=money.format(id==='period-low'
        ?Math.min(...data.map(p=>+p.value)):Math.max(+data[0].value,...data.slice(1).map(p=>+p.high)));
    }
    const net=data[last].net-(lifetime?0:data[0].net);
    document.getElementById('net-total').textContent=money.format(net);
    document.getElementById('gain-label').textContent=lifetime?'Lifetime gain':ytd?'YTD gain':'Period gain';
    document.getElementById('gain-total').textContent=money.format(data[last].value-data[last].net);
    draw();
    // Only the chart preference survives navigation. No account or valuation data.
    try {
      sessionStorage.setItem(rangeKey,JSON.stringify([range,data[0].date,data[last].date]));
    } catch {}
  }
  ranges.onclick=e=>{ if(e.target.dataset.length)setRange(e.target.dataset.length); };
  dates.onchange=()=>setRange('custom');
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
    // Lifetime shows annual checkpoints. Bounded windows place observations and flows on their dates.
    const days=data.map(p=>Date.parse(p.date));
    const position=stamp=>(stamp-days[0])/(days[last]-days[0]||1);
    const steps=lifetime?[]:data.slice(1).flatMap(p=>p.steps.map(([day,net])=>[position(Date.parse(day)),net]));
    const values=[...data.flatMap(p=>[+p.value,+p.net]),...steps.map(s=>s[1])];
    if(ytd)values.push(...data.slice(1).map(p=>+p.high));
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
    const x=i=>left+span*(last?(lifetime?i/last:position(days[i])):0.5);
    const y=v=>height-32-(height-52)*(v-bottom)/(top-bottom);
    ticks.forEach((v,i)=>{
      add('line',{x1:left,x2:width-6,y1:y(v),y2:y(v),stroke:'#dbe3e2'});
      add('text',{x:left-8,y:y(v)+4,'text-anchor':'end'},axis[i]);
    });
    for(const [key,color] of [['value','#006d61'],['net','#5265a0']]){
      const path=[];
      if(key==='net'&&!lifetime){
        let prior=data[0].net;
        path.push([x(0),y(prior)]);
        for(const [fraction,net] of steps){
          const at=left+span*fraction;
          path.push([at,y(prior)],[at,y(net)]);
          prior=net;
        }
        path.push([x(last),y(prior)]);
      }else data.forEach((p,i)=>path.push([x(i),y(p[key])]));
      add('polyline',{points:path.join(' '),fill:'none',stroke:color,
        'stroke-width':key==='value'?3:2,'stroke-dasharray':key==='net'?'6 5':'none'});
      if(last<40)data.forEach((p,i)=>add('circle',{cx:x(i),cy:y(p[key]),r:3,fill:color}));
    }
    const long=days[last]-days[0]>366*86400000;
    let previous=-Infinity;
    data.forEach((p,i)=>{
      if(long&&!lifetime&&i&&i!==last&&!p.annual)return;
      if(long&&!lifetime&&i&&i!==last&&p.year===data[0].year)return;
      if(i!==last&&(x(i)-previous<59||x(last)-x(i)<59))return;
      const label=lifetime?(p.annual?p.year:'YTD'):ytd&&i===0?'Open':
        long?String(p.year):shortDate.format(days[i]);
      add('text',{x:x(i),y:height-8,'text-anchor':i===last?'end':'middle'},label);
      previous=x(i);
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
      const read=dateText(point)+' · '+money.format(point.value)+' value · '+money.format(point.net)+(lifetime?' contributed':' opening plus net flows');
      document.getElementById('reading').textContent=read;
      chart.setAttribute('aria-valuenow',selected);
      chart.setAttribute('aria-valuetext',read);
    }
    chart.onpointerdown=chart.onpointermove=e=>{
      const px=e.clientX-chart.getBoundingClientRect().left;
      let nearest=0;
      for(let i=1;i<=last;i++)if(Math.abs(x(i)-px)<Math.abs(x(nearest)-px))nearest=i;
      inspect(nearest);
    };
    chart.onpointerleave=e=>{if(e.pointerType==='mouse')inspect(last)};
    chart.onkeydown=e=>{
      const target={Home:0,End:last,ArrowLeft:selected-1,ArrowRight:selected+1,ArrowUp:selected+1,ArrowDown:selected-1}[e.key];
      if(target!==undefined){e.preventDefault();inspect(target)}
    };
    chart.replaceChildren(svg);
    inspect(selected);
  }
  let startRange='0';
  try {
    const [range,firstDate,lastDate]=JSON.parse(sessionStorage.getItem(rangeKey)||'[]');
    const button=Array.from(ranges.children).find(b=>b.dataset.length===range && !b.disabled);
    if(button && range==='custom'){
      const start=historyPoints.findIndex(p=>p.date===firstDate);
      const end=historyPoints.findIndex(p=>p.date===lastDate);
      if(start>=0 && end>start){
        from.value=start;
        to.value=end;
        startRange=range;
      }
    }else if(button)startRange=range;
  } catch {}
  setRange(startRange);
  new ResizeObserver(draw).observe(chart);
}
