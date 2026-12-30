/* Read-only camera summaries. A blank column means no recorded value. */
(function () {
  'use strict';
  const {el,qs,clear,api,shiftDate,todayStr8,fmtDuration} = BM;
  const metrics = {
    feed_cnt:['喂奶','次'], bottle_ml:['瓶喂','ml'], breast_min:['亲喂','分'],
    sleep_min:['睡眠','分'], pee:['小便','次'], poop:['大便','次'], med:['用药','次'],
    celsius:['体温','℃'], weight_kg:['体重','kg'], height_cm:['身长','cm']
  };
  function value(row,key) {
    const v = key==='celsius' ? row.temp?.celsius : row[key] ?? row.growth?.[key];
    return Number.isFinite(v) && v>0 ? v : null;
  }
  const format = (n,key) => !n ? '—' : metrics[key][1]==='分' ? fmtDuration(n) : n+' '+metrics[key][1];
  const layout = `
    <div class="card workspace-line trend-controls">
      <div class="ws-options" id="trendPeriod" aria-label="统计天数">
        <button data-days="7">7 天</button><button data-days="14">14 天</button><button data-days="30">30 天</button>
      </div>
      <label>截至 <input id="trendEnd" type="date"></label>
      <button class="btn ghost small" id="trendToday">回到今天</button>
      <button class="btn ghost small" id="trendRefresh">刷新</button>
      <a class="link spacer" id="trendExport" hidden>按此范围导出 ›</a>
    </div>
    <div id="trendStatus" role="status">正在读取相机汇总…</div>
    <section class="card" id="trendBody" hidden>
      <div class="workspace-line">
        <div><h2 id="trendName"></h2><div id="trendRange" class="ws-muted"></div></div>
        <select id="trendMetric" class="spacer" aria-label="趋势指标"></select>
      </div>
      <div class="trend-tiles" id="trendTotals"></div>
      <div class="workspace-line">
        <strong id="trendCaption"></strong><span class="ws-muted spacer" id="trendStats"></span>
      </div>
      <div id="trendGraph" role="group" aria-label="每日记录，点击查看当天汇总"></div>
      <p class="hint">点选日期查看当天汇总。横线表示该项没有可用记录。睡眠按开始日期统计，进行中的时长截至读取时。</p>
    </section>
    <section class="card" id="dayCard" hidden>
      <div class="workspace-line">
        <h2 id="trendDay"></h2>
        <a id="trendDiary" class="link spacer">成长日记 ›</a>
        <a id="trendCare" class="btn small ghost">查看与补录</a>
      </div>
      <div id="trendDetails"></div>
    </section>`;

  function render(view, query) {
    view.innerHTML=layout;
    const get = id=>qs('#'+id,view);
    const end=get('trendEnd'), metric=get('trendMetric'), graph=get('trendGraph');
    const daysButtons=get('trendPeriod').querySelectorAll('button');
    let span=[7,14,30].includes(Number(query.get('days'))) ? Number(query.get('days')) : 7;
    let selected=query.get('date'), data, ticket=0;
    for(const [name,[label]] of Object.entries(metrics)) metric.add(new Option(label,name));
    if (Object.hasOwn(metrics,query.get('metric'))) metric.value=query.get('metric');
    end.value=query.get('end') || todayStr8();
    function select(row) {
      selected=row.date;
      const params=new URLSearchParams({end:data.end,days:span,date:selected,metric:metric.value});
      history.replaceState(null,'','#/trends?'+params);
      for(const bar of graph.children) bar.setAttribute('aria-pressed',String(bar.dataset.date===selected));
      get('trendDay').textContent=selected+' '+BM.weekday8(selected);
      get('trendDiary').href='#/diary?date='+selected;
      get('trendCare').href='#/care?date='+selected;
      const detail=clear(get('trendDetails'));
      if (Object.keys(metrics).some(key=>value(row,key))) detail.append(BM.careTiles(row));
      else detail.append(el('p','ws-muted','这一天暂无可汇总的记录，可以进入记录页核对或补录。'));
    }
    function draw() {
      if (!data) return;
      const key=metric.value, [label,unit]=metrics[key];
      for(const btn of get('trendTotals').children) btn.setAttribute('aria-pressed',String(btn.dataset.key===key));
      const values=data.days.map(row=>value(row,key));
      const logged=values.filter(v=>v!==null);
      const max=Math.max(1,...logged);
      get('trendCaption').textContent=label+'（'+unit+'）';
      const measure=!(key in data.totals);
      get('trendStats').textContent = !logged.length ? '这段时间暂无此项记录' :
        '有记录 '+logged.length+' 天 · '+(measure ? '最近一次 '+format(logged.at(-1),key) :
          '合计 '+format(data.totals[key],key));
      clear(graph);
      data.days.forEach((row,i)=>{
        const n=values[i], btn=el('button','trend-day');
        btn.dataset.date=row.date;
        btn.setAttribute('aria-label',row.date+' '+label+' '+(n ? format(n,key) : '未记录'));
        btn.title=btn.getAttribute('aria-label');
        const column=el('span','trend-bar');
        const bar=el('span','trend-fill');
        bar.style.height=n ? Math.max(2,n/max*100)+'%' : '0';
        column.append(bar);
        btn.append(el('span','trend-value',n || '—'),column,el('small','',row.date.slice(5).replace('-','/')));
        btn.onclick=()=>select(row);
        graph.append(btn);
      });
      select(data.days.find(d=>d.date===selected) || data.days.at(-1));
      const current=qs('[aria-pressed=true]',graph);
      graph.scrollLeft=current.offsetLeft-graph.clientWidth/2+current.offsetWidth/2;
    }
    function show() {
      get('trendName').textContent=(data.demo?'演示 · ':'')+(data.name || '当前宝宝')+'的照护记录';
      get('trendRange').textContent=data.start+' 至 '+data.end+' · '+span+' 天';
      const total=clear(get('trendTotals'));
      for (const k of ['feed_cnt','bottle_ml','sleep_min','pee']) {
        const btn=el('button','trend-total');
        btn.dataset.key=k;
        btn.append(el('span','',metrics[k][0]+'合计'),el('strong','',format(data.totals[k],k)));
        btn.onclick=()=>{ metric.value=k; draw(); };
        total.append(btn);
      }
      get('trendExport').href='#/export?from='+data.start+'&to='+data.end;
      get('trendBody').hidden=get('dayCard').hidden=get('trendExport').hidden=false;
      draw();
    }
    async function load() {
      const id=++ticket;
      data=null;
      end.max=todayStr8();
      end.min=shiftDate(end.max,span-366);
      if (!end.value || end.value>end.max) end.value=end.max;
      if (end.value<end.min) end.value=end.min;
      for (const button of daysButtons) button.setAttribute('aria-pressed',String(Number(button.dataset.days)===span));
      get('trendBody').hidden=get('dayCard').hidden=get('trendExport').hidden=true;
      const status=clear(get('trendStatus'));
      status.hidden=false;
      status.textContent='正在读取相机汇总…';
      try {
        const result=await api('/api/trends?days='+span+'&end='+end.value);
        if (id!==ticket) return;
        data=result;
        status.hidden=true;
        show();
      } catch (err) {
        if (id!==ticket) return;
        status.hidden=false;
        clear(status).append(BM.noticeBox('暂时无法读取照护趋势',err.message));
        const link=el('a','link','检查相机连接 ›');
        link.href='#/system';
        status.append(link);
      }
    }
    end.onchange=()=>{selected=null;load();};
    for(const button of daysButtons) button.onclick=()=>{span=Number(button.dataset.days);load();};
    get('trendRefresh').onclick=load;
    get('trendToday').onclick=()=>{end.value=selected=todayStr8();load();};
    metric.onchange=draw;
    load();
    return ()=>{ ticket++; };
  }
  BM.pages['/trends']={render};
})();
