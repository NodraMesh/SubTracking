import html
import json


WIDGET_HTML = r"""
<style>
*{box-sizing:border-box}body{margin:0;color:var(--tg-theme-text-color);font:14px system-ui;background:transparent}
#app{display:grid;gap:9px}.top{display:flex;justify-content:space-between;align-items:center;font-weight:700;font-size:17px}
.muted{color:var(--tg-theme-hint-color);font-size:12px}.card{border:1px solid var(--tg-theme-section-separator-color);border-radius:14px;padding:11px;background:var(--tg-theme-secondary-bg-color);display:grid;gap:7px}
.line{display:flex;align-items:center;justify-content:space-between;gap:8px}.name{font-weight:650;font-size:15px;overflow-wrap:anywhere}.price{font-weight:700;white-space:nowrap}
.meta{color:var(--tg-theme-hint-color);font-size:12px}.actions{display:flex;gap:7px}.actions button{flex:1}
button{border:0;border-radius:10px;padding:8px 10px;font:600 13px system-ui;background:var(--tg-theme-button-color);color:var(--tg-theme-button-text-color)}
button.secondary{background:var(--tg-theme-bg-color);color:var(--tg-theme-text-color);border:1px solid var(--tg-theme-section-separator-color)}
button.paid{background:#176b45;color:#fff}button.danger{background:#713638;color:#fff}
.green{border-color:#247653;background:color-mix(in srgb,#176b45 14%,var(--tg-theme-secondary-bg-color))}
.yellow{border-color:#8c7624;background:color-mix(in srgb,#a58a20 14%,var(--tg-theme-secondary-bg-color))}
.orange{border-color:#94552b;background:color-mix(in srgb,#a95422 14%,var(--tg-theme-secondary-bg-color))}
#status{min-height:14px;color:var(--tg-theme-hint-color);font-size:11px;text-align:center}
</style>
<div id="app">
 <div class="top"><span>SubTracking</span><span class="muted" id="count"></span></div>
 <div id="items"></div><div id="empty" class="muted" hidden></div><div id="status"></div>
</div>
<script>
(function(){
 const W=window.TelegramWidget;
 const app=document.getElementById('items'),count=document.getElementById('count'),empty=document.getElementById('empty'),status=document.getElementById('status');
 let busy=false;
 function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
 function render(){
  let d={};try{d=JSON.parse(W.chatData||'{}')}catch(e){}
  const ru=d.lang==='ru',items=Array.isArray(d.items)?d.items:[];
  count.textContent=String(d.count??items.length);
  empty.hidden=items.length>0;empty.textContent=ru?'Подписок пока нет. Добавьте первую в приложении.':'No subscriptions yet. Add your first one in the app.';
  app.innerHTML=items.map(x=>'<div class="card '+esc(x.color)+'"><div class="line"><span class="name">'+esc(x.name)+'</span><span class="price">'+esc(x.price)+' '+esc(x.currency)+'</span></div><div class="line"><span class="meta">'+(ru?'Списание: ':'Charge: ')+esc(x.date)+'</span><span class="meta">'+esc(x.daysLabel)+'</span></div><div class="actions"><button class="paid" data-act="paid" data-id="'+x.id+'">'+(ru?'Оплачено +30 дн.':'Paid +30 days')+'</button><button class="secondary" data-act="delete" data-id="'+x.id+'">'+(ru?'Удалить':'Delete')+'</button></div></div>').join('');
 }
 async function act(action,id){
  if(busy)return;busy=true;status.textContent=(W.chatData&&JSON.parse(W.chatData).lang==='ru')?'Обработка…':'Updating…';
  try{const a=await W.request(action+':'+id);if(a&&a.result){try{const r=JSON.parse(a.result);if(r.message)status.textContent=r.message;}catch(e){status.textContent=a.result;}}}
  catch(e){status.textContent=e.code==='RATE_LIMITED'?'Please wait': 'Could not update. Try again.';}
  finally{busy=false;}
 }
 app.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;
  const id=b.dataset.id,action=b.dataset.act;
  if(action==='paid'){act('paid',id);return;}
  if(action==='delete'){
   const ru=(W.chatData&&JSON.parse(W.chatData).lang==='ru');
   const card=b.closest('.card');
   if(card.dataset.confirm==='1'){act('delete',id);return;}
   card.dataset.confirm='1';b.textContent=ru?'Подтвердить':'Confirm';b.className='danger';
   const cancel=document.createElement('button');cancel.className='secondary';cancel.textContent=ru?'Отмена':'Cancel';cancel.onclick=()=>{card.dataset.confirm='';b.textContent=ru?'Удалить':'Delete';b.className='secondary';cancel.remove();};b.after(cancel);
  }
 });
 W.onEvent('chatDataChanged',render);render();W.ready();
})();
</script>
"""


def build_widget_state(items, russian: bool) -> str:
    from datetime import date

    today = date.today()
    rows = []
    for item in items[:4]:
        days = (item.renewal_date - today).days
        color = "orange" if days <= 5 else "yellow" if days <= 20 else "green"
        days_label = (
            ("Просрочено" if days == 0 else f"Просрочено на {abs(days)} дн." if days < 0 else f"Через {days} дн.") if russian
            else ("Due today" if days == 0 else f"Overdue {abs(days)}d" if days < 0 else f"In {days} days")
        )
        rows.append({
            "id": item.id,
            "name": item.service_name[:32],
            "price": f"{float(item.price):.2f}",
            "currency": item.currency,
            "date": item.renewal_date.strftime("%d.%m.%Y" if russian else "%d %b %Y"),
            "daysLabel": days_label,
            "color": color,
        })
    state = {"lang": "ru" if russian else "en", "count": len(items), "items": rows}
    return json.dumps(state, ensure_ascii=False, separators=(",", ":"))
