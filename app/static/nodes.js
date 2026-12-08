'use strict';
document.addEventListener('DOMContentLoaded',()=>{
  const cards=document.getElementById('machine-cards');if(!cards)return;
  let loading=false;
  const labels={online:'Đã kết nối',offline:'Mất kết nối',not_connected:'Chưa kết nối'};
  async function update(){
    if(loading||document.hidden)return;loading=true;
    try{
      const response=await fetch('/api/nodes');if(!response.ok)throw new Error();
      const data=await response.json();
      cards.replaceChildren(...data.nodes.map(node=>{
        const card=el('article','',`machine-card ${node.state}`),title=el('h3','Máy '+node.id+' · '+node.owner);
        card.append(title,el('span',labels[node.state],'machine-state'),el('p',node.purpose));
        const active=node.workers.filter(worker=>worker.online && worker.job_status==='running' && worker.current_job);
        const running=node.workers.filter(worker=>worker.online && ['scheduler','monitor','web'].includes(worker.role));
        const mainActivity=node.state==='not_connected'?'Chưa nhận tín hiệu từ máy':
          node.state==='offline'?'Mất kết nối · không nhận được heartbeat':
          active.length?active.map(worker=>worker.activity).join(' · '):
          running.length?'Đang chạy nền · '+running.map(worker=>worker.activity).join(' · '):
          'Đang chờ tác vụ';
        const summary=el('p');
        summary.append(el('strong','Trạng thái chính'),el('br'),el('span',mainActivity));
        card.append(summary);
        const list=el('ul');
        node.workers.forEach(worker=>{const li=el('li');li.append(el('strong',worker.id),el('span',worker.activity));list.append(li);});
        if(!node.workers.length)list.append(el('li','Chưa nhận được heartbeat từ ứng dụng trên máy này.'));
        const counts=el('dl','','machine-counts');
        const work=node.work, kinds=work.kinds;
        const metrics=[['Tác vụ hoàn thành',work.completed],['Mẫu YouTube',work.samples]];
        if(node.id===1)metrics.push(['Bài đã xuất bản',work.posts]);
        if(node.id===2)metrics.push(['Lượt kiểm tra kết nối',work.monitor_checks||0]);
        if(node.id===3 || (node.id===1 && kinds.cache_cover))metrics.push(['Tác vụ ảnh hoàn thành',kinds.cache_cover||0]);
        if(node.id===4 || (node.id===1 && work.notifications))metrics.push(['Thông báo đã gửi',work.notifications]);
        if(node.id===4)metrics.push(['Lượt phục vụ web/API',work.requests]);
        for(const [label,value] of metrics){
          const box=el('div');
          box.append(el('dt',label),el('dd',number(value)));
          counts.append(box);
        }
        card.append(list,counts);
        card.append(el('small',`Thử lại ${number(work.retries)} · Hết lượt thử ${number(work.dead)}`));
        card.append(el('small',node.last_heartbeat?'Heartbeat gần nhất: '+date(node.last_heartbeat):'Đang chờ thành viên khởi động worker'));
        const link=el('a','Xem log máy '+node.id);link.href='/logs?node='+node.id;card.append(link);return card;
      }));
      $('machine-updated').textContent='Web đang được phục vụ bởi Máy '+data.served_by+' · Kiểm tra '+date(data.at)+'. '+data.scope;
      const events=$('live-events');
      if(events&&Number(new URLSearchParams(location.search).get('page')||1)===1&&!events.querySelector('details[open]')){
        const result=await fetch('/api/logs?'+new URLSearchParams(location.search)+'&limit=50');
        if(result.ok){const rows=await result.json();events.replaceChildren(...rows.map(row=>{
          const detail=el('details','','event'),summary=el('summary');
          summary.append(el('time',date(row.at)),el('span',row.level,'level '+row.level.toLowerCase()),el('strong',row.event),el('span',row.worker_id+(row.job_id?' · tác vụ '+row.job_id:'')));
          detail.append(summary,el('pre',JSON.stringify(row.details,null,2)));return detail;
        }));if(!rows.length)events.append(el('p','Chưa có log phù hợp bộ lọc.'));}
      }
    }catch(error){$('machine-updated').textContent='Không đọc được trạng thái server. Đang giữ kết quả lần trước và thử lại sau 15 giây.';}
    finally{loading=false;}
  }
  update();setInterval(update,15000);
});
