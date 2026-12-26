'use strict';
const $ = id => document.getElementById(id);
const esc = v => String(v ?? '—').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const pct = n => n == null ? '—' : esc(n)+'%';
const weeks = Object.keys(data.state.weeks).sort().reverse();
const book = Object.values(data.state.weeks[weeks[0]]);
const statuses = ['All statuses','New on last session','Watching','Triggered','Improving','Invalidated','Expired','Missing'];
const tabs = ['Today','New this week','Investments','Research list','Sectors','Actions','Validation','Health','NSE vs BSE'];
let view = 0;
const options = items => items.map(x=>'<option>'+esc(x)+'</option>').join('');
$('week').innerHTML = options(weeks);
$('status').innerHTML = options(statuses);
const stale = Date.now()-Date.parse(data.date+'T15:30:00+05:30') > 90*3600000;
$('stamp').textContent = 'NSE  /  '+data.date+(stale?'  ·  STALE':'  ·  EOD');
const n = s => book.filter(r=>r.status===s).length;
const topNames = data.today.slice(0,3).map(r=>esc(r.symbol)).join(' · ');
$('brief').innerHTML = '<small>DAILY REVIEW  /  '+esc(data.market.regime.toUpperCase())+'</small><h1>'+
    (topNames || 'No qualifying setups')+'</h1><p>'+data.today.length+' qualified today · '+
    book.filter(r=>r.first===data.date).length+' added today · '+book.length+' this week · '+
    n('Triggered')+' triggered · '+n('Improving')+' improving · '+n('Invalidated')+' invalidated</p>';
$('stats').innerHTML = [['Nifty 50 · 20d',pct(data.market.nifty)],['Positive · 20d',pct(data.market.breadth)],
    ['Usable / EQ',data.eligible+' / '+data.universe],['Sector mapped',data.mapped],['Financial peers',data.funds.filter(f=>f.score!=null).length]]
    .map(([k,v])=>'<div><small>'+k+'</small><strong>'+v+'</strong></div>').join('');
$('health').innerHTML = stale || data.warnings.length ? '<div class="note">'+(stale?'Stale snapshot. ':'')+
    esc(data.warnings.join(' · '))+'</div>' : '';
const table = (headers,rows) => '<div class="box"><table><thead><tr>'+headers.map(h=>'<th>'+h+'</th>').join('')+
    '</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const link = s => '<a target="_blank" rel="noopener noreferrer" href="https://www.tradingview.com/chart/?symbol=NSE%3A'+
    encodeURIComponent(s).replace(/'/g,'%27')+'">'+esc(s)+' ↗</a>';
const nameCell = r => link(r.symbol)+'<small>'+esc(r.sector)+'</small>';
const details = (r,label) => '<details><summary>'+esc(label)+'</summary>'+r.reasons.map(esc).join('<br>')+
    (r.history?'<hr>Original factors above<br>'+Object.entries(r.history).map(([d,v])=>esc(d)+' · '+esc(v)).join('<br>'):'')+'</details>';
function draw(){
    $('tabs').innerHTML = tabs.map((s,i)=>'<button class="'+(view===i?'active':'')+'">'+s+'</button>').join('');
    Array.from($('tabs').children).forEach((b,i)=>b.onclick=()=>{view=i;$('search').value='';draw();});
    $('week').hidden = $('status').hidden = view!==1;
    $('search').hidden = view===6 || view===7;
    const matches = s=>s.toLowerCase().includes($('search').value.trim().toLowerCase());
    let html='', rows=[];
    if(view<4){
        rows = [data.today,Object.values(data.state.weeks[$('week').value]),data.funds,Object.values(data.state.research)][view]
            .filter(r=>matches([r.symbol,r.sector,...(r.setups||[])].join(' ')))
            .filter(r=>view!==1 || !$('status').selectedIndex || ($('status').selectedIndex===1 ? r.first===data.date : r.status===$('status').value))
            .sort((a,b)=>(b.score??-1)-(a.score??-1));
        if(view<2){
            html=table(['Chart','Score','Status','Close','Trigger','Stop','ATR14','Risk','Setup & points'],rows.map(r=>{
                const status=r.status || 'Qualified';
                return [nameCell(r),esc(r.score),'<span class="'+(status==='Invalidated'?'bad':'good')+'">'+esc(status)+'</span><small>'+
                    esc(r.first||data.date)+'</small>',esc(r.close),esc(r.trigger),esc(r.stop),esc(r.atr),pct(r.risk),details(r,r.setups.join(' + '))];
            }));
            html+='<p>Today shows fresh levels. New this week tracks the original levels from first sighting. Expand a setup for factor points and weekly score history.</p>';
        }else{
            html=table(['Chart','Peer score','Cohort','Period','Published','First seen','Factors'],rows.map(r=>
                [nameCell(r),esc(r.score),esc(r.peers),esc(r.period),esc(r.published),esc(r.first),details(r,r.status||'Peer percentiles')]));
            html+='<p>At least three comparable issuers required. Governance flags exclude a rank. Research retains past leaders across weeks.</p>';
        }
    }else if(view===4){
        rows=Object.entries(data.market.sectors).filter(([k])=>matches(k)).sort((a,b)=>b[1]-a[1]);
        html=table(['Industry','Median 20d','vs Nifty (pp)','Relative scale'],rows.map(([k,v])=>
            [esc(k),pct(v),(v-data.market.nifty).toFixed(2),'<progress max="40" value="'+Math.max(0,20+v)+'"></progress>']));
    }else if(view===5){
        rows=data.actions.filter(r=>matches(r.join(' ')));
        html=table(['Chart','Ex date','Corporate action'],rows.map(([s,d,a])=>[link(s),esc(d),esc(a)]));
    }else if(view===6){
        html='<p><b>Exploratory only · No validated strategies.</b> Five-session blocks, next-day trigger, 20 bp per side. Current sector labels, unadjusted prices and missing sessions can bias results. Nifty price index covers matching blocks.</p>'+
            table(['Strategy','Blocks','Trades','Return','Max DD','Win','Expectancy','Turnover','Nifty','Gaps'],Object.entries(data.replay.stats).map(([s,r])=>
                [esc(s),r.holds,r.trades,pct(r.total),pct(r.drawdown),pct(r.win),pct(r.expectancy),r.turnover+'×',pct(r.nifty),r.gaps]))+
            '<p>Out-of-sample selections · '+(data.replay.choices.map(r=>esc(r.join(' '))).join(' / ')||'Insufficient history')+'</p>';
    }else if(view===8){
        const focus=new Set(data.today.map(r=>r.symbol));
        rows=(data.pairs||[]).filter(r=>matches(r.symbol+' '+r.bse))
            .sort((a,b)=>Number(focus.has(b.symbol))-Number(focus.has(a.symbol)));
        html='<p>Same ISIN and session · Today’s candidates first. Differences in closing prices can reflect liquidity or timing. BSE share uses traded quantities across both venues.</p>'+
            table(['NSE','BSE','NSE close','BSE close','Difference','BSE volume','BSE share','Review'],rows.map(r=>
                [link(r.symbol),esc(r.bse),esc(r.close),esc(r.price),pct(r.spread),esc(r.volume),pct(r.share),
                (focus.has(r.symbol)?'Candidate ':'')+(Math.abs(r.spread)>=1?'Check close':'')]));
    }else{
        html=table(['Coverage','Value'],[['Generated IST',esc(data.built)],['Archive',esc(data.start)+' to '+esc(data.date)],
            ['NSE / BSE matches',(data.pairs||[]).length],['Sessions',data.sessions],['Delivery',data.delivery+' / '+data.universe],['Feed notices',data.warnings.length]])+
            '<p>Last successful build only. Check GitHub Actions for later failures.</p>';
    }
    if(view===8 && !data.pairs?.length) html='<div class="box"><p>No verified BSE comparison for this session. See feed notices above. NSE scores are independent.</p></div>';
    $('count').textContent=(view<6||view===8)?rows.length+' rows':'';
    $('list').innerHTML=(view<6||(view===8&&data.pairs?.length))&&!rows.length?'<div class="box"><p>No matching rows. Check filters and feed coverage.</p></div>':html;
}
$('search').oninput=$('status').onchange=$('week').onchange=draw;
draw();
