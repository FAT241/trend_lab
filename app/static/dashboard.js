'use strict';
(()=>{
  let analytics=null,hours=24,loading=false,expanded=false,dirty=false;
  const stateLabels={rising:'Đang tăng',falling:'Đang giảm',flat:'Không đổi',unmeasured:'Chưa đủ mẫu'};
  const stateColors={rising:'teal',falling:'orange',flat:'blue',unmeasured:'gray'};
  function renderTopics(){
    if(!analytics)return;
    const query=$('topic-search').value.trim().toLocaleLowerCase('vi'),state=$('state-filter').value;
    const rows=analytics.ranking.filter(row=>(!query||row.topic.toLocaleLowerCase('vi').includes(query))&&(state==='all'||row.state===state));
    const sort=$("topic-sort").value;
    rows.sort((a,b)=>(b[sort]??-Infinity)-(a[sort]??-Infinity));
    const limit=expanded?40:6;
    $('trends-table').replaceChildren(...rows.slice(0,limit).map(row=>{
      const tr=el('tr'),topic=el('td'),link=el('a',row.topic,'topic-link'),meta=el('small',row.kind==='hashtag'?'Báo cáo hashtag':'Hashtag trong video');link.href='/trends/'+row.id;topic.append(link,meta);
      const score=el('td'),meter=el('meter');meter.min=0;meter.max=100;meter.value=row.score;meter.textContent=row.score;score.append(meter,document.createTextNode(' '+row.score.toFixed(1)));
      const signal=el('td');signal.append(el('span',stateLabels[row.state],'signal '+row.state));
      const growth=row.growth===null?'—':new Intl.NumberFormat('vi-VN',{maximumFractionDigits:2,signDisplay:'exceptZero'}).format(row.growth)+'%';
      const delta=el('td',growth,'growth '+row.state);if(row.growth!==null)delta.append(el('small',row.kind==='hashtag'?'theo ngày':'ước tính mỗi giờ'));
      tr.append(topic,score,signal,delta,el('td',String(row.source_count)));return tr;
    }));
    if(!rows.length){const tr=el('tr'),td=el('td','Không có chủ đề phù hợp bộ lọc.');td.colSpan=5;tr.append(td);$('trends-table').append(tr);}
    $('topic-count').textContent=`Hiển thị ${Math.min(rows.length,limit)} / ${rows.length} chủ đề`;
    if($('expand-topics')){$('expand-topics').textContent=expanded?'Thu gọn danh sách':'Xem thêm chủ đề';$('expand-topics').hidden=rows.length<=6;}
  }
  let videos=[],detectExpanded=false;
  function renderDetection(){
    const sort=$('detection-sort').value;
    const priority={rising_video:2,candidate:1,watch:0};
    const measurement=(video,key)=>key==='date' ? Date.parse(video.created_at||'') : video.detection[key];
    const descending=(left,right)=>Number.isFinite(right) ?
      (Number.isFinite(left)?right-left:1) : (Number.isFinite(left)?-1:0);
    const metric=sort==='priority'?'measured_views_per_hour':sort;
    const rows=videos.slice().sort((a,b)=>
      (sort==='priority'?priority[b.detection.state]-priority[a.detection.state]:0)
      || descending(measurement(a,metric),measurement(b,metric))
      || String(a.id).localeCompare(String(b.id)));
    $('detection-expand').hidden=rows.length<=6;
    $('detection-expand').textContent=detectExpanded?'Thu gọn':'Xem thêm video';
        $('detection-videos').replaceChildren(...rows.slice(0,detectExpanded?rows.length:6).map(video=>{
          const tr=el('tr'),name=el('td'),link=el('a',shortVideoTitle(video.title));link.href=video.url;link.target='_blank';link.rel='noopener noreferrer';name.append(link,el('small','Đăng '+date(video.created_at)));
          const d=video.detection,state=el('td',({rising_video:'Đang tăng đạt ngưỡng',candidate:'Ứng viên',watch:'Chưa đạt'})[d.state]);
          state.append(el('small',d.reasons.join(' · ')||'Lượt xem và tốc độ tăng đạt ngưỡng qua nhiều mẫu'));
          const publication=video.publication;
          const writing=el('td');
          if(publication?.state==='published'){
            const link=el('a','Đã có bài');link.href='/blog/'+publication.slug;writing.append(link);
          }else if(publication){
            writing.textContent=({pending:'Đang chờ viết',running:'AI đang viết',retry:'Chờ thử lại',dead:'Hết lượt thử'})[publication.state];
            if(publication.error && publication.state!=='running')writing.append(el('small',publication.error));
          }else{
            writing.textContent=d.state==='rising_video'?'Chưa xếp bài':'—';
          }
          tr.append(name,el('td',number(d.views)),el('td',d.likes==null?'—':number(d.likes)),el('td',d.measured_views_per_hour===null?'Chờ mẫu':number(d.measured_views_per_hour)+'/giờ'),el('td',d.growth_percent_per_hour==null?'—':number(d.growth_percent_per_hour)+'%'),state,writing);return tr;
        }));
    if(!rows.length){
      const tr=el('tr'),td=el('td','Chưa có video để xếp hạng.');
      td.colSpan=7;tr.append(td);$('detection-videos').append(tr);
    }
  }
  async function refresh(){
    if(loading){dirty=true;return;}loading=true;dirty=false;const requestedHours=hours;$('refresh-dashboard').disabled=true;
    try{
      const [statusResponse,chartResponse,detectionResponse]=await Promise.all([fetch('/api/status'),fetch('/api/analytics?hours='+hours),fetch('/api/detection')]);
      if(!statusResponse.ok||!chartResponse.ok)throw new Error('Không kết nối được server. Đang giữ dữ liệu lần gần nhất.');
      const status=await statusResponse.json();analytics=await chartResponse.json();
      if(detectionResponse.ok){
        const detection=await detectionResponse.json();
        $('detection-summary').textContent=`Đã xét ${detection.videos.length} video riêng biệt · ${detection.counts.rising_video} video tăng đạt ngưỡng · ${detection.counts.candidate} ứng viên · ${detection.counts.watch} chưa đạt. Không đếm các lần đọc lại thành video mới.`;
        videos=detection.videos;renderDetection();
      }
      document.querySelectorAll('[data-count]').forEach(node=>node.textContent=number(status.counts[node.dataset.count]));
      $('freshness').textContent=status.live_fresh?'Đã nhận được dữ liệu video gần đây':'Chưa có mẫu video mới trong hai chu kỳ gần nhất';
      const quota=$('search-quota');
      if(quota){
        const budget=status.runtime.youtube_search_budget?.value;
        const day=new Intl.DateTimeFormat('sv-SE',{timeZone:'America/Los_Angeles',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
        const current=budget?.day===day;
        const used=current?budget.used:0;
        const remaining=current && budget.exhausted?0:Math.max(0,90-used);
        quota.textContent=`Tìm kiếm YouTube · còn ${remaining}/90 lượt của cụm · đã dùng ${used} lượt theo bộ đếm nội bộ`+
          (current && budget.exhausted?' · YouTube báo hết quota.':'.');
      }
      if($('search-status'))$('search-status').textContent='YouTube Data API · kiểm tra bảng phổ biến Việt Nam mỗi 5 phút · tìm theo chủ đề tiếng Việt mỗi 20 phút.';
      $('freshness').closest('.insight-band').classList.toggle('warning',!status.live_fresh);
      const analysis=status.runtime.analysis?.value; if(analysis)$('publishing-status').textContent=`Đã phân tích ${analysis.candidates} chủ đề · ${analysis.writer_pending||0} bài đang chờ/viết · ${analysis.blocked?.already_covered||0} chủ đề trùng với bài đã đăng hoặc tác vụ viết hiện có · ${analysis.blocked?.insufficient_context_or_sponsored||0} chủ đề thiếu ngữ cảnh hoặc có tài trợ · ${analysis.blocked?.trend_not_confirmed||0} mục chưa xác nhận xu hướng`;
      $('fast-targets').replaceChildren(...status.fast_watch.targets.slice().sort((a,b)=>(a.age_seconds??Infinity)-(b.age_seconds??Infinity)).slice(0,6).map(target=>{
        const li=el('li'),link=el('a',shortVideoTitle(target.title||('Video '+target.id.replace('v:',''))));link.href=target.url;link.target='_blank';link.rel='noopener noreferrer';
        const seconds=target.age_seconds;li.append(link,el('small',seconds===null?'Chưa có mẫu':`Đọc bộ đếm cách đây ${Math.round(seconds)} giây · ${date(target.last_sample)}`));if(target.created_at)li.append(el('small','Video đăng '+date(target.created_at)));return li;
      }));
      if(!status.fast_watch.targets.length)$('fast-targets').append(el('li','Đang chọn video từ dữ liệu nguồn.'));
      $('alert-status').textContent=status.alerts.length?'Thông báo gần nhất: '+status.alerts[0].topic+' · '+(status.alerts[0].sent_at?date(status.alerts[0].sent_at):'đang chờ gửi'):'Chưa có chủ đề mới đủ điều kiện thông báo.';
      TrendCharts.line($('activity-chart'),analytics.timeline,[{key:'video',name:'YouTube'}],{label:'Số mẫu thực tế mỗi '+analytics.bucket_seconds/60+' phút',area:true,height:245});
      $('activity-total').textContent=number(analytics.timeline.reduce((n,r)=>n+r.video,0))+' mẫu';
      $('chart-updated').textContent='Cập nhật '+date(status.at);
      TrendCharts.donut($('state-chart'),analytics.states);
      $('state-legend').replaceChildren(...Object.entries(analytics.states).map(([key,value])=>{const item=el('div'),label=el('span'),dot=el('i','',`legend-dot ${stateColors[key]}`);label.append(dot,document.createTextNode(stateLabels[key]));item.append(label,el('strong',String(value)));return item;}));
      TrendCharts.bars($('ranking-chart'),analytics.ranking.slice(0,8),{labelKey:'topic',valueKey:'score',max:100,link:true});
      renderTopics();
    }catch(error){$('freshness').textContent=error.message;$('freshness').closest('.insight-band').classList.add('warning');}
    finally{loading=false;$('refresh-dashboard').disabled=false;if(hours!==requestedHours||dirty)setTimeout(refresh,250);}
  }
  document.addEventListener('DOMContentLoaded',()=>{
    const toggle=$('menu-toggle'),sidebar=$('sidebar'),mobile=matchMedia('(max-width:760px)');
    const setMenu=(expanded)=>{toggle?.setAttribute('aria-expanded',String(expanded));toggle?.setAttribute('aria-label',expanded?'Đóng điều hướng':'Mở điều hướng');sidebar.classList.toggle('is-open',expanded);sidebar.inert=mobile.matches&&!expanded;if($('nav-backdrop'))$('nav-backdrop').hidden=!expanded;};
    setMenu(false);mobile.addEventListener('change',()=>setMenu(false));
    toggle?.addEventListener('click',()=>{const expanded=toggle.getAttribute('aria-expanded')!=='true';setMenu(expanded);if(expanded)sidebar.querySelector('a')?.focus();});
    [$('menu-close'),$('nav-backdrop')].forEach(button=>button?.addEventListener('click',()=>{setMenu(false);toggle.focus();}));
    document.addEventListener('keydown',event=>{if(event.key==='Escape'&&toggle?.getAttribute('aria-expanded')==='true'){setMenu(false);toggle.focus();}});
    if($('topbar-date'))$('topbar-date').textContent=new Intl.DateTimeFormat('vi-VN',{day:'2-digit',month:'long',year:'numeric'}).format(new Date());
    if(document.body.dataset.page!=='dashboard'||!$('activity-chart'))return;
    $('topic-search').addEventListener('input',renderTopics);$('state-filter').addEventListener('change',renderTopics);
    $('expand-topics')?.addEventListener('click',()=>{expanded=!expanded;renderTopics();});
    $('detection-sort').addEventListener('change',renderDetection);
    $('detection-expand').addEventListener('click',()=>{detectExpanded=!detectExpanded;renderDetection();});
    $('topic-sort').addEventListener('change',renderTopics);
    $('refresh-dashboard').addEventListener('click',refresh);
    $('time-filter').querySelectorAll('button').forEach(button=>button.addEventListener('click',()=>{hours=Number(button.dataset.hours);$('time-filter').querySelectorAll('button').forEach(item=>{item.classList.toggle('active',item===button);item.setAttribute('aria-pressed',String(item===button));});refresh();}));
    refresh();setInterval(()=>{if(!document.hidden)refresh();},30000);
    if(location.hostname.endsWith('.trycloudflare.com')){
      $('stream-status').textContent='Link chia sẻ · tự cập nhật mỗi 30 giây';
    }else if(window.EventSource){
      const stream=new EventSource('/api/events');let pending;
      stream.addEventListener('ready',()=>{$('stream-status').textContent='Đã kết nối cập nhật trực tiếp';refresh();});
      stream.addEventListener('update',()=>{clearTimeout(pending);pending=setTimeout(refresh,400);});
      stream.onerror=()=>{$('stream-status').textContent='Đang nối lại · dự phòng cập nhật mỗi 30 giây';};
      window.addEventListener('pagehide',()=>stream.close(),{once:true});
    }
  });
})();

document.addEventListener('DOMContentLoaded',()=>{
  const period=$('ranking-period'), body=$('ranking-body'), note=$('ranking-note');
  if(!period)return;
  let request=0, expanded=false;
  const expand=$('ranking-expand');
  $('ranking-sort').addEventListener('change',loadRankings);
  expand.addEventListener('click',()=>{expanded=!expanded;loadRankings();});
  async function loadRankings(){
    const current=++request;
    body.replaceChildren();
    note.textContent='Đang tải bảng xếp hạng…';
    try{
      const response=await fetch('/api/topic-rankings?period='+period.value+'&sort='+$('ranking-sort').value);
      if(!response.ok)throw new Error();
      const data=await response.json();
      if(current!==request)return;
      const coverage=data.coverage;
      note.textContent=(data.rankings.length?'':'Chưa có hashtag trong kỳ này. ')+(coverage.first_seen?
        'Dữ liệu nhóm ghi nhận từ '+date(coverage.first_seen)+' đến '+date(coverage.last_seen)+'.':'Chưa có dữ liệu YouTube.');
      expand.hidden=data.rankings.length<=6;
      expand.textContent=expanded?'Thu gọn':'Xem thêm';
      const key=$('ranking-sort').value;
      data.rankings.sort((a,b)=>b[key]-a[key]);
      body.replaceChildren(...data.rankings.slice(0,expanded?20:6).map((row,index)=>{
        const tr=el('tr'), sources=el('td');
        row.sources.forEach(source=>{
          const link=el('a',shortVideoTitle(source.title));
          link.href=source.url;link.target='_blank';link.rel='noopener noreferrer';
          sources.append(link,el('br'));
        });
        tr.append(el('td',String(index+1)),el('td',row.topic),el('td',number(row.videos)),el('td',number(row.channels)),sources);
        return tr;
      }));
    }catch(error){if(current===request)note.textContent='Không tải được bảng xếp hạng.';}
  }
  period.addEventListener('change',()=>{expanded=false;loadRankings();});
  loadRankings();
});

document.addEventListener('DOMContentLoaded',()=>{
  const panel=document.getElementById('topic-comparison');
  if(!panel)return;
  const hours=$('compare-hours'),sort=$('compare-sort'),chart=$('compare-chart'),note=$('compare-note');
  let data,serial=0;
  function render(){
    if(!data)return;
    const metric=r=>sort.value==='gain'?r.current-r.previous:sort.value==='loss'?r.previous-r.current:r[sort.value];
    const comparable=data.measured.length===2;
    const rows=data.topics.slice().sort((a,b)=>metric(b)-metric(a)||a.tag.localeCompare(b.tag)).slice(0,10);
    const max=Math.max(1,...rows.flatMap(r=>[r.current,r.previous]));
    chart.replaceChildren();
    note.textContent='Kỳ trước '+date(data.start)+' – '+date(data.middle)+'. Kỳ này đến '+date(data.end)+'.';
    if(!data.first_sample||Date.parse(data.first_sample)>Date.parse(data.start))note.textContent+=' Lịch sử chỉ phủ một phần khoảng đã chọn.';
    if(!comparable&&['gain','loss'].includes(sort.value)){note.textContent+=' Chưa đủ hai kỳ để so chênh lệch.';return;}
    if(!rows.length){note.textContent+=' Chưa có video đạt ngưỡng trong mẫu.';return;}
    for(const row of rows){
      const block=el('div',null,'comparison-row');block.append(el('strong',row.tag));
      for(const [key,label] of [['previous','Kỳ trước'],['current','Kỳ này']]){
        const line=el('div'),bar=document.createElement('progress');
        bar.max=max;bar.value=row[key];bar.setAttribute('aria-label',label+' '+row.tag);
        line.append(el('span',label),bar,el('b',data.measured.includes(key)?number(row[key]):'—'));
        block.append(line);
      }
      chart.append(block);
    }
  }
  async function load(){
    const epoch=++serial;
    try{
      const response=await fetch('/api/topic-comparison?hours='+hours.value);
      if(!response.ok)throw Error();
      const result=await response.json();if(epoch!==serial)return;
      data=result;render();
    }catch{if(epoch===serial){data=null;chart.replaceChildren();note.textContent='Chưa tải được dữ liệu hai kỳ.';}}
  }
  hours.onchange=load;sort.onchange=render;load();setInterval(()=>{if(!document.hidden)load();},60000);
});
