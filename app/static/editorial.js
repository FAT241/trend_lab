'use strict';
document.addEventListener('DOMContentLoaded',()=>{
  if($('article-live')){
    let busy=false;
    const refreshCounters=async()=>{
      if(document.hidden||busy)return;busy=true;
      try{
        const response=await fetch('/api/posts/'+$('article-live').dataset.postId+'/metrics',{cache:'no-store'});
        if(!response.ok)return;
        const rows=await response.json();
        document.querySelectorAll('[data-live-entity]').forEach(node=>{
          const row=rows[node.dataset.liveEntity];if(!row)return;
          node.querySelectorAll('[data-metric]').forEach(span=>span.textContent=row[span.dataset.metric]===null?'—':number(row[span.dataset.metric]));
          node.querySelector('[data-metric-time]').textContent='Lúc thu thập: '+date(row.observed_at);
        });
      }catch(error){/* Keep the last timestamp when the server is unavailable. */}
      finally{busy=false;}
    };
    setInterval(refreshCounters,30000);document.addEventListener('visibilitychange',refreshCounters);
  }
  if(document.body.dataset.page==='blog'&&$('blog-search')){
    let selected='all';
    const filter=()=>{const query=$('blog-search').value.trim().toLocaleLowerCase('vi');let visible=0;document.querySelectorAll('.filter-post').forEach(post=>{const show=(selected==='all'||post.dataset.state===selected)&&post.dataset.title.toLocaleLowerCase('vi').includes(query);post.hidden=!show;if(show)visible++;});if($('blog-empty'))$('blog-empty').hidden=visible>0;};
    $('blog-search').addEventListener('input',filter);
    let refreshing=false;
    const updateBlog=async()=>{
      if(document.hidden||refreshing)return;
      refreshing=true;
      try{
        const response=await fetch('/api/posts'+location.search,{cache:'no-store'});
        if(!response.ok)throw new Error('Không đọc được bài mới');
        const posts=await response.json(),latest=String(posts[0]?.id||'');
        const cards=document.querySelectorAll('#blog-feed .filter-post');
        if((posts.length===50&&!document.querySelector('.pager [rel=next]')&&posts.at(-1)?.title!==cards[49]?.dataset.title)||latest!==$('blog-feed').dataset.latestPostId||posts.length!==cards.length||
            posts.some((post,i)=>cards[i]?.dataset.title!==post.title)){
          const page=await fetch('/blog'+location.search,{cache:'no-store'});
          if(!page.ok)throw new Error('Không tải được bản tin');
          const feed=new DOMParser().parseFromString(await page.text(),'text/html').getElementById('blog-feed');
          if(!feed)throw new Error('Thiếu danh sách bài');
          $('blog-feed').replaceWith(document.importNode(feed,true));filter();
          $('blog-update-status').textContent='Đã cập nhật bản tin mới · Bài mới nhất ở đầu. Bộ lọc hiện tại vẫn được giữ.';
        }else{
          for(const post of posts){
            const card=document.querySelector('[data-cover-post="'+post.id+'"]');
            if(!card||!post.metrics)continue;
            for(const counter of card.querySelectorAll('[data-counter]')){
              const value=post.metrics[counter.dataset.counter];
              counter.textContent=value==null?'—':number(value);
            }
          }
        }
      }catch(error){$('blog-update-status').textContent='Chưa kiểm tra được bài mới; đang giữ danh sách hiện tại và sẽ thử lại.';}
      finally{refreshing=false;}
    };
    setInterval(updateBlog,30000);
    document.addEventListener('visibilitychange',updateBlog);
    document.querySelectorAll('[data-blog-filter]').forEach(button=>button.addEventListener('click',()=>{selected=button.dataset.blogFilter;document.querySelectorAll('[data-blog-filter]').forEach(item=>{item.classList.toggle('active',item===button);item.setAttribute('aria-pressed',String(item===button));});filter();}));
  }
  if($('topic-chart')){
    (async()=>{try{const response=await fetch('/api/trends');if(!response.ok)throw new Error('Không tải được chủ đề');const rows=await response.json();const trend=rows.find(row=>row.id===$('topic-chart').dataset.trend);if(!trend)throw new Error('Chủ đề không còn trong mẫu phân tích hiện tại.');
      if(trend.evidence.curve?.length){TrendCharts.line($('topic-chart'),trend.evidence.curve,[{key:'value',name:'Chỉ số phổ biến'}],{label:'Chỉ số phổ biến theo ngày',area:true});$('topic-chart-note').textContent='Nguồn YouTube Data API · Chỉ số 0–100 do nguồn chuẩn hóa.';}
      else{const video=trend.evidence.sources.find(row=>row.provider==='youtube_api');if(!video)throw new Error('Chưa có lịch sử bộ đếm để vẽ.');const historyResponse=await fetch('/api/videos/'+encodeURIComponent(video.entity_id)+'/history');if(!historyResponse.ok)throw new Error('Không tải được lịch sử');const history=await historyResponse.json();TrendCharts.line($('topic-chart'),history.map(row=>({...row,timestamp:new Date(row.observed_at).getTime()/1000})),[{key:'views',name:'Lượt xem'}],{label:'Lịch sử lượt xem được nguồn công bố',area:true});$('topic-chart-note').textContent='Video minh họa: '+shortVideoTitle(video.title);}
    }catch(error){TrendCharts.empty($('topic-chart'),error.message);}})();
  }
});
