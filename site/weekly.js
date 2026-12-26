(() => {
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = v => typeof v === 'number' ? v.toFixed(2) : '–';
  let data;
  let marks;
  try { marks = JSON.parse(localStorage.getItem('weekly_review') || '{}'); } catch (_) { marks = {}; }
  function render() {
    const week = $('week').value, category = $('category').value;
    const entries = Object.entries(data.weeks[week]?.[category] || {});
    const query = $('search').value.toLowerCase().trim();
    const filtered = entries.filter(([s,e]) => (s + ' ' + (e.snapshot.sector || '')).toLowerCase().includes(query))
      .sort((a,b) => b[1].last_seen.localeCompare(a[1].last_seen) || a[0].localeCompare(b[0]));
    $('summary').textContent = filtered.length + ' of ' + entries.length + ' candidates · data through ' + data.as_of;
    const body = $('rows');
    body.innerHTML = '';
    for (const [sym,e] of filtered) {
      const tr = document.createElement('tr');
      const s = e.snapshot;
      const reasons = [...new Set(Object.values(e.events).flat())].join('; ');
      const symbol = s.in_fno ? '<a href="index.html#/stock/' + encodeURIComponent(sym) + '">' + esc(sym) + '</a>' : esc(sym);
      tr.innerHTML = '<td>' + symbol + '</td><td>' + esc(s.sector || '–') +
        '</td><td>' + esc(e.first_seen) + '</td><td>' + esc(e.last_seen) + '</td><td>' + esc(reasons) +
        '</td><td>' + fmt(s.close) + '</td><td>' + fmt(s.rsi) + '</td><td>' + fmt(s.rs_1m) +
        '</td><td>' + fmt(s.cagr_3y_pct) + '</td><td></td>';
      const key = week + '|' + category + '|' + sym;
      const select = document.createElement('select');
      for (const label of ['Unreviewed','Watching','Reviewed','Dismissed']) {
        const option = document.createElement('option'); option.textContent = label; select.appendChild(option);
      }
      select.value = marks[key] || 'Unreviewed';
      select.onchange = () => { marks[key] = select.value; try { localStorage.setItem('weekly_review', JSON.stringify(marks)); } catch (_) {} };
      tr.lastElementChild.appendChild(select);
      body.appendChild(tr);
    }
  }
  fetch('data/weekly.json', {cache:'no-cache'}).then(r => {if (!r.ok) throw Error(); return r.json();}).then(d => {
    data = d;
    for (const w of Object.keys(d.weeks).sort().reverse()) {
      const opt = document.createElement('option'); opt.value = w; opt.textContent = 'Week of ' + w; $('week').appendChild(opt);
    }
    $('week').onchange = $('category').onchange = $('search').oninput = render;
    render();
  }).catch(() => { $('summary').textContent = 'Weekly data is unavailable. Run the daily pipeline first.'; });
})();
