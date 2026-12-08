'use strict';
const $ = (id) => document.getElementById(id);
const number = (value) => new Intl.NumberFormat('vi-VN').format(value);
const date = (value) => value ? new Intl.DateTimeFormat('vi-VN', {dateStyle:'short',timeStyle:'short',timeZone:'Asia/Ho_Chi_Minh'}).format(new Date(value)) : 'Chưa có';
const el = (tag, text, className) => {const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;};

if(document.body.dataset.page==='data'){
  async function drawHistory(){
    const id=$('history-video').value,metric=$('history-metric').value;
    if(!id)return;
    try{
      const response=await fetch('/api/videos/'+encodeURIComponent(id)+'/history');
      if(!response.ok)throw new Error('Không đọc được lịch sử');
      const rows=await response.json();
      if(!rows.length){$('history-note').textContent='Chưa có mẫu.';return;}
      const values=rows.map(row=>Number(row[metric]??0)),low=Math.min(...values),high=Math.max(...values);
      TrendCharts.line($('data-history-chart'),rows.map(row=>({...row,timestamp:new Date(row.observed_at).getTime()/1000})),[{key:metric,name:$('history-metric').selectedOptions[0].textContent}],{label:'Lịch sử bộ đếm công khai của video',area:true});
      $('history-note').textContent=rows.length+' mẫu · '+date(rows[0].observed_at)+' đến '+date(rows.at(-1).observed_at)+(rows.length===1?' · Cần thêm mẫu để đo biến động.':' · Chênh lệch bộ đếm: '+number(values.at(-1)-values[0])+'.');
    }catch(error){$('history-note').textContent=error.message;}
  }
  $('history-video').addEventListener('change',drawHistory);$('history-metric').addEventListener('change',drawHistory);drawHistory();setInterval(drawHistory,60000);
}

if(document.body.dataset.page==='admin'){
  let token='';
  let reviewPosts=[];
  fetch('/api/posts').then(r=>r.json()).then(rows=>{
    reviewPosts=rows;
    $('review-post').replaceChildren(...rows.map(row=>{const option=el('option',row.title);option.value=row.id;return option;}));
    showReviewLink();
  }).catch(()=>{$('review-result').textContent='Không tải được danh sách bài.';});
  function showReviewLink(){const post=reviewPosts.find(p=>String(p.id)===$('review-post').value);if(post)$('review-post-link').href='/blog/'+post.slug;}
  $('review-post').addEventListener('change',showReviewLink);
  $('article-review-form').addEventListener('submit',async event=>{
    event.preventDefault();const values=Object.fromEntries(new FormData(event.target));
    ['post_id','grounding','clarity','usefulness'].forEach(key=>values[key]=Number(values[key]));
    $('review-submit').disabled=true;
    try{const result=await api('/api/admin/article-reviews','POST',values);$('review-result').textContent='Đã lưu đánh giá '+result.id+'. Xem tại trang Thực nghiệm.';}
    catch(error){$('review-result').textContent=error.message;}
    finally{$('review-submit').disabled=!token;}
  });
  let evaluationTrends=[];
  fetch('/api/trends').then(r=>r.json()).then(rows=>{
    evaluationTrends=rows;
    $('evaluation-topic').replaceChildren(...rows.map(row=>{const option=el('option',row.topic+' · '+row.state);option.value=row.id;return option;}));
    showEvidence();
  }).catch(()=>{$('evaluation-result').textContent='Không tải được chủ đề.';});
  function showEvidence(){const row=evaluationTrends.find(row=>row.id===$('evaluation-topic').value);$('evaluation-evidence').textContent=row?JSON.stringify(row.evidence,null,2):'Chưa có chủ đề để đánh giá.';}
  $('evaluation-topic').addEventListener('change',showEvidence);
  $('evaluation-form').addEventListener('submit',async(event)=>{
    event.preventDefault();const data=new FormData(event.target);
    try{const result=await api('/api/admin/evaluations','POST',{trend_id:$('evaluation-topic').value,label:data.get('label'),note:data.get('note')});$('evaluation-result').textContent='Đã lưu đánh giá số '+result.id+'. Xem thống kê tại trang Thực nghiệm.';}
    catch(error){$('evaluation-result').textContent=error.message;}
  });
  async function api(path,method='GET',body){
    const response=await fetch(path,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
    const data=await response.json();
    if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Yêu cầu không hợp lệ');
    return data;
  }
  async function loadWatchlist(){
    const drafts=await api('/api/admin/drafts');
    $('editorial-drafts').replaceChildren(...(drafts.length?drafts.map(draft=>{
      const details=el('details','', 'event'),summary=el('summary',draft.topic+' · '+draft.model),body=draft.body;
      details.append(summary,el('p',body.editor_note,'scope'),el('h3',body.title),el('p',body.summary));
      if(body.topic_explanation)details.append(el('h3','Chủ đề này là gì?'),el('p',body.topic_explanation));
      (body.paragraphs||[]).forEach(p=>details.append(el('h3',p.heading||'Phân tích'),el('p',p.text)));
      (body.creator_ideas||[]).forEach(idea=>details.append(el('h3',idea.angle),el('p',idea.hook||''),el('p',idea.action),el('p','Cách kiểm tra: '+idea.measure)));
      details.append(el('h3','Góc nhìn nghiên cứu'),el('p',body.research_notes||''),el('p',body.caveat||'','scope'));
      return details;
    }):[el('p','Chưa có bản nháp cần bổ sung ngữ cảnh.')]));
    const sources=await api('/api/admin/watchlist');
    const rows=sources.map(source=>{
      const row=el('div',undefined,'watch-row'),text=el('a',shortVideoTitle(source.label||'Mở video trên YouTube'));
      text.href=source.url;text.target='_blank';text.rel='noopener noreferrer';
      const toggle=el('button',source.active?'Tạm dừng':'Bật theo dõi');toggle.type='button';
      toggle.addEventListener('click',async()=>{try{await api('/api/admin/watchlist/'+source.id,'PUT',{url:source.url,label:source.label,active:!source.active});await loadWatchlist();}catch(error){$('auth-result').textContent=error.message;}});
      const remove=el('button','Xóa nguồn');remove.type='button';
      remove.addEventListener('click',async()=>{if(!window.confirm('Xóa video này khỏi danh sách theo dõi bổ sung?'))return;try{await api('/api/admin/watchlist/'+source.id,'DELETE');await loadWatchlist();}catch(error){$('auth-result').textContent=error.message;}});
      row.append(text,toggle,remove);return row;
    });
    $('watchlist').replaceChildren(...(rows.length?rows:[el('p','Chưa có video bổ sung. Hệ thống vẫn tự tìm video từ Creative Center.')]));
  }
  $('auth-form').addEventListener('submit',async(event)=>{
    event.preventDefault();token=$('admin-token').value;$('admin-token').value='';
    try{await loadWatchlist();$('trigger').disabled=false;$('watch-submit').disabled=false;$('evaluation-submit').disabled=false;$('review-submit').disabled=false;$('auth-result').textContent='Đã kết nối quản trị.';}
    catch(error){token='';$('trigger').disabled=true;$('watch-submit').disabled=true;$('evaluation-submit').disabled=true;$('review-submit').disabled=true;$('auth-result').textContent=error.message;}
  });
  $('trigger').addEventListener('click',async()=>{
    $('trigger').disabled=true;
    try{const result=await api('/api/admin/trigger-crawl','POST');$('auth-result').textContent='Đã thêm '+result.queued+' tác vụ vào hàng đợi.';}
    catch(error){$('auth-result').textContent=error.message;}
    finally{$('trigger').disabled=false;}
  });
  $('watch-form').addEventListener('submit',async(event)=>{
    event.preventDefault();const data=new FormData(event.target);
    try{await api('/api/admin/watchlist','POST',{url:data.get('url'),label:data.get('label'),active:true});event.target.reset();await loadWatchlist();$('auth-result').textContent='Đã lưu video. Lịch tự động sẽ đưa vào lượt thu thập tiếp theo.';}
    catch(error){$('auth-result').textContent=error.message;}
  });
}

function shortVideoTitle(value) {
  const title = value.split(/\r?\n/, 1)[0].trim();
  return title.length > 72 ? title.slice(0, 71).trimEnd() + '…' : title;
}
