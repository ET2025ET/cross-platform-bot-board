/* Handtecs site chat v20261019 - plain JS, XHR streaming */
(function(){
  if (window.__hlc) return; window.__hlc = 1;
  var en = (document.documentElement.lang || '').toLowerCase().indexOf('en') === 0 || location.pathname.indexOf('/en/') === 0;
  var T = en ? {
    fab:'Ask AI', title:'HANDTECS <span>AI</span>', sub:'SITE ASSISTANT · BETA',
    hi:'Hi! I\'m the HANDTECS assistant. Ask me about our courses, AI solutions or how to work with us.',
    chips:['What does HANDTECS do?','What courses do you offer?','How can we cooperate?'],
    ph:'Type your question…', send:'Send', note:'AI answers may be imperfect. For pricing & cooperation, ', wx:'contact us on WeChat',
    err:'Sorry, the assistant is unavailable. Please contact us via WeChat.'
  } : {
    fab:'AI 助手', title:'黑岩 <span>AI</span> 助手', sub:'HANDTECS · SITE ASSISTANT',
    hi:'你好！我是黑岩 HANDTECS 的 AI 助手，可以为你介绍我们的课程、AI 落地方案和合作方式。',
    chips:['你们公司做什么？','有哪些课程？','怎么合作？'],
    ph:'输入你的问题…', send:'发送', note:'AI 回答仅供参考，价格与合作请', wx:'扫码加微信',
    err:'抱歉，助手暂时不可用，请扫码加微信咨询。'
  };
  var LOGO = '/img/brand/hl-mark-black-v20261019.svg';
  var hist = [], busy = false, root, body, input, btn;

  function el(tag, cls, html){ var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function scroll(){ body.scrollTop = body.scrollHeight; }
  function add(role, text){ var m = el('div', 'hlc-m ' + (role === 'user' ? 'hlc-me' : 'hlc-bot')); m.textContent = text; body.appendChild(m); scroll(); return m; }
  function wx(e){ if (e) e.preventDefault(); close(); if (typeof window.openQR === 'function') window.openQR(e || {preventDefault:function(){}}); else location.href = en ? '/en/#contact' : '/#contact'; }

  function build(){
    root = el('div', 'hlc');
    var fab = el('button', 'hlc-fab', '<img src="' + LOGO + '" alt=""><i></i><span>' + T.fab + '</span>');
    fab.type = 'button'; fab.setAttribute('aria-label', T.fab); fab.onclick = open;
    var mask = el('div', 'hlc-mask'); mask.onclick = close;
    var panel = el('div', 'hlc-panel'); panel.setAttribute('role', 'dialog');
    var head = el('div', 'hlc-head', '<img src="' + LOGO + '" alt=""><div><b>' + T.title + '</b><small>' + T.sub + '</small></div>');
    var x = el('button', 'hlc-x', '&times;'); x.type = 'button'; x.setAttribute('aria-label', 'close'); x.onclick = close; head.appendChild(x);
    body = el('div', 'hlc-body');
    var foot = el('div', 'hlc-foot');
    var form = el('form', 'hlc-form');
    input = el('input'); input.type = 'text'; input.maxLength = 300; input.placeholder = T.ph; input.setAttribute('enterkeyhint', 'send');
    btn = el('button', null, T.send); btn.type = 'submit';
    form.appendChild(input); form.appendChild(btn);
    form.onsubmit = function(e){ e.preventDefault(); ask(input.value); };
    var note = el('div', 'hlc-note', T.note); var a = el('a', null, T.wx); a.href = '#'; a.onclick = wx; note.appendChild(a);
    foot.appendChild(form); foot.appendChild(note);
    panel.appendChild(head); panel.appendChild(body); panel.appendChild(foot);
    root.appendChild(fab); root.appendChild(mask); root.appendChild(panel);
    document.body.appendChild(root);
    add('assistant', T.hi);
    var chips = el('div', 'hlc-chips');
    T.chips.forEach(function(c){ var b = el('button', null, c); b.type = 'button'; b.onclick = function(){ ask(c); }; chips.appendChild(b); });
    body.appendChild(chips);
  }
  function open(e){ if (e && e.preventDefault) e.preventDefault(); root.className = 'hlc hlc-open'; scroll(); if (window.innerWidth > 600) setTimeout(function(){ input.focus(); }, 50); }
  function close(){ root.className = 'hlc'; }
  window.hlcOpen = open;

  function ask(q){
    q = (q || '').replace(/^\s+|\s+$/g, '').slice(0, 300);
    if (!q || busy) return;
    var chips = body.querySelector('.hlc-chips'); if (chips) chips.parentNode.removeChild(chips);
    input.value = ''; busy = true; btn.disabled = true;
    add('user', q); hist.push({role:'user', content:q});
    var m = add('assistant', ''); m.className += ' hlc-wait';
    var xhr = new XMLHttpRequest(), seen = 0;
    xhr.open('POST', '/chat-api/', true);
    xhr.setRequestHeader('Content-Type', 'application/json');
    xhr.timeout = 90000;
    xhr.onprogress = function(){ if (xhr.status === 200 && xhr.responseText.length > seen) { seen = xhr.responseText.length; m.className = 'hlc-m hlc-bot'; m.textContent = xhr.responseText; scroll(); } };
    function done(){
      busy = false; btn.disabled = false; m.className = 'hlc-m hlc-bot';
      var t = (xhr.status === 200 ? xhr.responseText : (xhr.status >= 400 && xhr.status < 600 && xhr.responseText && xhr.responseText.length < 200 ? xhr.responseText : '')) || T.err;
      m.textContent = t; scroll();
      if (xhr.status === 200) hist.push({role:'assistant', content:t}); else hist.pop();
      if (hist.length > 6) hist = hist.slice(-6);
    }
    xhr.onload = done; xhr.onerror = done; xhr.ontimeout = done;
    xhr.send(JSON.stringify({lang: en ? 'en' : 'zh', messages: hist.slice(-6)}));
  }

  function init(){
    build();
    var entries = document.querySelectorAll('[data-hlc-open]');
    for (var i = 0; i < entries.length; i++) entries[i].onclick = open;
    var fab = root.querySelector('.hlc-fab');
    if (entries.length && window.IntersectionObserver) {
      var vis = {};
      var io = new IntersectionObserver(function(list){
        list.forEach(function(en2, k){ vis[en2.target.__hlcId] = en2.isIntersecting; });
        var any = false; for (var key in vis) if (vis[key]) any = true;
        fab.className = 'hlc-fab' + (any ? ' hlc-hide' : '');
      });
      for (var j = 0; j < entries.length; j++) { entries[j].__hlcId = j; io.observe(entries[j]); }
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
