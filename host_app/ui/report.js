/* Daily handover, using only the active camera and this desktop session. */
(function () {
  'use strict';
  const {api,qs,clear,el,shiftDate,todayStr8,saveBlob}=BM;
  const layout=`
    <section class="card workspace-line trend-controls">
      <button class="btn small" id="reportPrev">前一天</button>
      <input type="date" id="reportDate" aria-label="日报日期">
      <button class="btn small" id="reportNext">后一天</button>
      <button class="btn ghost small" id="reportToday">今天</button>
      <button class="btn ghost small" id="reportRefresh">刷新</button>
      <button class="btn primary small spacer" id="reportSave" disabled>保存日报</button>
    </section>
    <div id="reportStatus" role="status"></div>
    <div id="reportBody" hidden>
      <section class="card report-summary">
        <div class="workspace-line"><h2 id="reportName"></h2><span class="ws-muted spacer" id="reportTime"></span></div>
        <div class="trend-tiles" id="reportTotals"></div>
      </section>
      <div class="workspace-grid report-grid" id="reportGrid"></div>
      <p class="ws-muted" id="reportNote"></p>
    </div>`;
  function render(view,query) {
    view.innerHTML=layout;
    const get=id=>qs('#'+id,view);
    const date=get('reportDate'), status=get('reportStatus'), body=get('reportBody');
    let timer, ticket=0, copy='', follow=!query.get('date');
    date.value=query.get('date') || todayStr8();
    function present(d) {
      const name=(d.demo?'演示 · ':'')+(d.baby?d.baby+' · ':'')+d.date+' '+d.weekday;
      const stamp='北京时间 '+d.today+' '+d.generated+' 汇总';
      get('reportName').textContent=name;
      get('reportTime').textContent=stamp+(d.today===d.date?' · 每分钟更新':'');
      const lines=['松果看护日报　'+name,stamp];
      const totals=clear(get('reportTotals'));
      const count=(n,unit)=>n==null?'未获取':n+' '+unit;
      for (const [label,value] of [['有效跟踪',d.movement[0]?.[1] || '暂无统计'],
          ['照护记录',count(d.care_count,'条')],['本次会话提醒',count(d.alert_count,'条')],
          ['相机保留录像',count(d.clips_error?null:d.clips.length,'段')]]) {
        const tile=el('div','trend-total',label);
        tile.append(el('strong','',value));
        totals.append(tile);
        lines.push(label+'　'+value);
      }
      const grid=clear(get('reportGrid'));
      function section(title,action,url,rows,hint) {
        const card=el('article','card'), head=el('div','card-head');
        const link=el('a','link spacer',action+' ›');
        link.href='#/'+url;
        head.append(el('h2','',title),link);
        card.append(head);
        lines.push('',title);
        for (const [left,right,href] of rows) {
          const row=el(href?'a':'div','ws-row');
          if (href) row.href=href;
          row.append(el('span','',left),el('span','',right+(href?' ›':'')));
          card.append(row);
          lines.push(left+'　'+right);
        }
        if (hint) {card.append(el('p','ws-muted',hint));lines.push(hint);}
        grid.append(card);
      }
      section('照护交接','记录','care?date='+d.date,d.care,d.care_hint ||
        (d.care_count?'仅汇总当前宝宝的已录入数据。':'当天没有录入照护记录。'));
      section('活动与相机事件','成长日记','diary?date='+d.date,[...d.movement,...d.events],d.movement.length?
        '相机按天统计候选事件。各类动作可重叠，与电脑收到的提醒分开计数。':'没有当天的活动统计，相机仅提供近 7 天的数据。');
      section('电脑提醒','提醒中心','alerts',d.alerts.map(a=>[a.title+' · '+a.count+' 条','最近 '+a.time]),
        '其中 '+d.unread+' 条未读。仅统计本次会话保留的最近 50 条中属于当天的提醒，已排除测试。');
      section('事件录像','事件中心','events',d.clips.slice(0,5).map(c=>[c.time+'　'+c.title,c.duration,
        '#/events?clip='+encodeURIComponent(c.id)]),d.clips_error || (d.clips.length?
        '按触发时间倒序，最多列出当天最近 5 段。':'相机当前没有保留当天的录像。'));
      get('reportNote').textContent=d.disclaimer;
      lines.push('',d.disclaimer);
      copy=lines.join('\r\n');
      body.hidden=false;
      get('reportSave').disabled=false;
    }
    async function load(background=false,retries=3) {
      clearTimeout(timer);
      const id=++ticket;
      date.max=todayStr8();
      date.min=shiftDate(date.max,-369);
      if (follow || !date.value || date.value>date.max || date.value<date.min) date.value=date.max;
      get('reportPrev').disabled=date.value===date.min;
      get('reportNext').disabled=date.value===date.max;
      if (background && document.hidden) return;
      if (!background || get('reportSave').dataset.date!==date.value) {
        body.hidden=true;
        get('reportSave').disabled=true;
        status.hidden=false;
        status.textContent='正在汇总当天记录…';
      }
      try {
        const data=await api('/api/report?date='+date.value);
        if (id!==ticket) return;
        status.hidden=true;
        present(data);
        get('reportSave').dataset.date=data.date;
      } catch (e) {
        if (id!==ticket) return;
        body.hidden=true;
        get('reportSave').disabled=true;
        status.hidden=false;
        if (retries && (e.code==='offline' || e.code==='busy' || e.code==='stale')) {
          status.textContent='等待相机同步，稍后自动重试…';
          timer=setTimeout(()=>load(true,retries-1),1800);
          return;
        }
        clear(status).append(BM.noticeBox('日报暂时无法生成',e.message));
        const link=el('a','link','检查相机连接 ›');
        link.href='#/setup';
        status.append(link);
      }
      if (id===ticket && date.value===date.max) timer=setTimeout(()=>load(true),60000);
    }
    function choose(value) {
      follow=!value;
      date.value=value || todayStr8();
      history.replaceState(null,'','#/report'+(follow?'':'?date='+date.value));
      load();
    }
    const visible=()=>{if (!document.hidden) load(true);};
    document.addEventListener('visibilitychange',visible);
    date.onchange=()=>choose(date.value);
    get('reportPrev').onclick=()=>choose(shiftDate(date.value,-1));
    get('reportNext').onclick=()=>choose(shiftDate(date.value,1));
    get('reportToday').onclick=()=>choose('');
    get('reportRefresh').onclick=()=>load();
    get('reportSave').onclick=()=>saveBlob(new Blob(['\ufeff',copy],{type:'text/plain;charset=utf-8'}),
      'BabyMind-'+date.value+'.txt');
    load();
    return ()=>{ticket++;clearTimeout(timer);document.removeEventListener('visibilitychange',visible);};
  }
  BM.pages['/report']={render};
})();
