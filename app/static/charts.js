/* Small SVG charts: source values stay inspectable with keyboard and data tables. */
'use strict';
window.TrendCharts=(()=>{
  const ns='http://www.w3.org/2000/svg';
  const colors=['#13866c','#6293d1','#e69556','#a0aebc'];
  const format=n=>new Intl.NumberFormat('vi-VN',{notation:Math.abs(n)>=100000?'compact':'standard',maximumFractionDigits:1}).format(n);
  function svgEl(tag,attrs={},text){const node=document.createElementNS(ns,tag);Object.entries(attrs).forEach(([key,value])=>node.setAttribute(key,value));if(text!==undefined)node.textContent=text;return node;}
  function empty(target,text='Chưa đủ dữ liệu để vẽ biểu đồ.'){target.replaceChildren(Object.assign(document.createElement('p'),{className:'chart-empty',textContent:text}));}
  function line(target,rows,series,{label='Biểu đồ dữ liệu',timeKey='timestamp',height=240,area=false}={}){
    if(!rows.length){empty(target);return;}
    const width=Math.max(320,target.clientWidth||800),left=48,right=14,top=18,bottom=34,plotW=width-left-right,plotH=height-top-bottom;
    const max=Math.max(1,...rows.flatMap(row=>series.map(s=>Number(row[s.key]??0))));
    const xs=rows.map(row=>Number(row[timeKey])),start=Math.min(...xs),end=Math.max(...xs);
    const x=t=>left+(t-start)/Math.max(1,end-start)*plotW,y=v=>top+plotH-Number(v)/max*plotH;
    const svg=svgEl('svg',{viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':label,class:'line-chart'});
    svg.append(svgEl('title',{},label));
    for(let i=0;i<=4;i++){
      const value=max*i/4,py=y(value);svg.append(svgEl('line',{x1:left,y1:py,x2:width-right,y2:py,class:'grid-line'}));
      svg.append(svgEl('text',{x:left-10,y:py+4,'text-anchor':'end',class:'axis-label'},format(value)));
    }
    const timeFormat=new Intl.DateTimeFormat('vi-VN',{hour:'2-digit',minute:'2-digit',...(end-start>86400?{day:'2-digit',month:'2-digit'}:{}),timeZone:'Asia/Ho_Chi_Minh'});
    const ticks=Math.min(width<450?3:5,rows.length);
    for(let i=0;i<ticks;i++){
      const row=rows[Math.round(i*(rows.length-1)/Math.max(1,ticks-1))];
      svg.append(svgEl('text',{x:x(row[timeKey]),y:height-8,'text-anchor':i===0?'start':i===ticks-1?'end':'middle',class:'axis-label'},timeFormat.format(new Date(row[timeKey]*1000))));
    }
    series.forEach((s,index)=>{
      const path=rows.map((row,i)=>(i?'L':'M')+x(row[timeKey]).toFixed(2)+' '+y(row[s.key]??0).toFixed(2)).join(' ');
      if(area)svg.append(svgEl('path',{d:path+` L${x(xs.at(-1))} ${y(0)} L${x(xs[0])} ${y(0)}Z`,fill:colors[index],opacity:'.07'}));
      svg.append(svgEl('path',{d:path,fill:'none',stroke:colors[index],'stroke-width':2.5,'stroke-linejoin':'round','vector-effect':'non-scaling-stroke'}));
      if(rows.length<=60)rows.forEach(row=>{svg.append(svgEl('circle',{cx:x(row[timeKey]),cy:y(row[s.key]??0),r:rows.length===1?4:2,fill:colors[index]}));});
    });
    const tooltip=document.createElement('div');tooltip.className='chart-tooltip';tooltip.setAttribute('role','status');tooltip.textContent='Chọn điểm trên biểu đồ';tooltip.hidden=true;
    const focusLine=svgEl('line',{x1:0,x2:0,y1:top,y2:height-bottom,stroke:'#7a8b99','stroke-dasharray':'4 4',visibility:'hidden'});svg.append(focusLine);
    const inspect=(row)=>{focusLine.setAttribute('x1',x(row[timeKey]));focusLine.setAttribute('x2',x(row[timeKey]));focusLine.setAttribute('visibility','visible');tooltip.hidden=false;tooltip.textContent=timeFormat.format(new Date(row[timeKey]*1000))+' · '+series.map(s=>s.name+': '+format(row[s.key]??0)).join(' / ');};
    const layer=svgEl('rect',{x:left,y:top,width:plotW,height:plotH,fill:'transparent',tabindex:'0','aria-label':label+'. Dùng phím trái, phải để xem từng điểm.'});
    let selected=rows.length-1;
    layer.addEventListener('pointermove',event=>{const box=svg.getBoundingClientRect();const px=(event.clientX-box.left)/box.width*width;const targetTime=start+(px-left)/plotW*(end-start);selected=rows.reduce((best,row,i)=>Math.abs(row[timeKey]-targetTime)<Math.abs(rows[best][timeKey]-targetTime)?i:best,0);inspect(rows[selected]);});
    layer.addEventListener('pointerleave',()=>{tooltip.hidden=true;focusLine.setAttribute('visibility','hidden');});
    layer.addEventListener('focus',()=>inspect(rows[selected]));layer.addEventListener('blur',()=>{tooltip.hidden=true;focusLine.setAttribute('visibility','hidden');});
    layer.addEventListener('keydown',event=>{if(['ArrowRight','ArrowLeft','Home','End'].includes(event.key)){event.preventDefault();selected=event.key==='Home'?0:event.key==='End'?rows.length-1:Math.max(0,Math.min(rows.length-1,selected+(event.key==='ArrowRight'?1:-1)));inspect(rows[selected]);}});
    svg.append(layer);
    target.replaceChildren(svg,tooltip);
  }
  function donut(target,values){
    const entries=Object.entries(values),total=entries.reduce((sum,[,value])=>sum+value,0);
    const svg=svgEl('svg',{viewBox:'0 0 220 200',role:'img','aria-label':'Phân bố trạng thái chủ đề: '+entries.map(([k,v])=>k+' '+v).join(', ')});
    const palette={rising:'#13866c',falling:'#df8155',flat:'#6293d1',unmeasured:'#c6cfd8'};
    let offset=0;const circumference=2*Math.PI*70;
    svg.append(svgEl('circle',{cx:110,cy:100,r:70,fill:'none',stroke:'#eef2f5','stroke-width':22}));
    entries.forEach(([key,value])=>{if(value&&total){const length=value/total*circumference;svg.append(svgEl('circle',{cx:110,cy:100,r:70,fill:'none',stroke:palette[key],'stroke-width':22,'stroke-dasharray':`${Math.max(0,length-2)} ${circumference}`,'stroke-dashoffset':-offset,transform:'rotate(-90 110 100)'}));offset+=length;}});
    svg.append(svgEl('text',{x:110,y:101,'text-anchor':'middle',class:'donut-number'},String(total)),svgEl('text',{x:110,y:123,'text-anchor':'middle',class:'axis-label'},'chủ đề trong mẫu'));
    target.replaceChildren(svg);
  }
  function bars(target,rows,{labelKey='label',valueKey='value',max=null,color=colors[0],link=false}={}){
    if(!rows.length){empty(target);return;}
    const upper=max??Math.max(1,...rows.map(row=>Number(row[valueKey])));
    const list=document.createElement('div');list.className='bar-list';
    rows.forEach(row=>{const wrap=document.createElement('div');wrap.className='bar-row';const title=document.createElement(link?'a':'span');title.className='bar-label';title.textContent=row[labelKey];if(link)title.href='/trends/'+row.id;const value=document.createElement('strong');value.textContent=format(row[valueKey]);const svg=svgEl('svg',{viewBox:'0 0 300 7','aria-hidden':'true',class:'bar-track'});svg.append(svgEl('rect',{x:0,y:0,width:300,height:7,rx:3,fill:'#edf2f5'}),svgEl('rect',{x:0,y:0,width:Math.min(300,Math.max(0,Number(row[valueKey])/upper*300)),height:7,rx:3,fill:color}));wrap.append(title,value,svg);list.append(wrap);});target.replaceChildren(list);
  }
  return {line,donut,bars,empty};
})();
