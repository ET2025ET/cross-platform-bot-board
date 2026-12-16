/**
 * 跨平台 Bot工作台 — 本机服务端预览前端。
 * 调用同源 /api/*，账号、申请、订单、工作台、评论均保存在本机 SQLite。
 * 不要向外部 API POST，不要发送邮件，不要连接邮件服务器，不要在控制台打印密码或令牌。
 */
(function (global) {
  'use strict';

  var PHONE_RE = /^1[3-9]\d{9}$/;
  var EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  function qs(name) {
    try {
      return new URLSearchParams(location.search).get(name);
    } catch (e) {
      return null;
    }
  }

  function safeNext(next) {
    if (!next || typeof next !== 'string') return '/apply/';
    if (next.charAt(0) !== '/') return '/apply/';
    if (next.indexOf('//') === 0 || next.indexOf('\\') >= 0) return '/apply/';
    if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(next)) return '/apply/';
    var allowed = ['/apply/', '/register/', '/login/', '/pay/', '/opened/', '/workbench/', '/'];
    for (var i = 0; i < allowed.length; i++) {
      if (next === allowed[i] || next.indexOf(allowed[i]) === 0) return next;
    }
    return '/apply/';
  }

  function validatePhone(phone) {
    if (!phone) return '请填写手机号';
    if (!PHONE_RE.test(phone)) return '请输入有效的中国大陆手机号';
    return '';
  }

  function validateEmail(email) {
    if (!email) return '请填写邮箱';
    if (!EMAIL_RE.test(email)) return '请输入有效的邮箱地址';
    return '';
  }

  function validatePassword(pass) {
    if (!pass) return '请填写密码';
    if (pass.length < 8) return '密码至少 8 位';
    return '';
  }

  function setStatus(el, msg, type) {
    if (!el) return;
    el.className = 'wb-status' + (type ? ' ' + type : '');
    el.textContent = msg || '';
  }

  function setStatusHtml(el, html, type) {
    if (!el) return;
    el.className = 'wb-status' + (type ? ' ' + type : '');
    el.innerHTML = html || '';
  }

  function api(path, opts) {
    opts = opts || {};
    var headers = {};
    var body = opts.body;
    if (body && typeof body === 'object') {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    return fetch(path, {
      method: opts.method || 'GET',
      credentials: 'include',
      headers: headers,
      body: body
    }).then(function (res) {
      return res
        .json()
        .catch(function () {
          return { ok: false, error: '本机服务端无响应，请确认已启动 python3 serve.py' };
        })
        .then(function (data) {
          data = data || {};
          if (typeof data.ok === 'undefined') data.ok = res.ok;
          data._status = res.status;
          return data;
        });
    }).catch(function () {
      return { ok: false, error: '本机服务端无响应，请确认已启动 python3 serve.py', _status: 0 };
    });
  }

  function me() {
    return api('/api/me');
  }

  function formatTime(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso).replace('T', ' ').slice(0, 16);
    function pad(n) {
      return n < 10 ? '0' + n : String(n);
    }
    return (
      d.getFullYear() +
      '-' +
      pad(d.getMonth() + 1) +
      '-' +
      pad(d.getDate()) +
      ' ' +
      pad(d.getHours()) +
      ':' +
      pad(d.getMinutes())
    );
  }

  function bindSessionBar(sessionEl, actor, loginNext) {
    if (!sessionEl) return;
    sessionEl.innerHTML = '';
    if (!actor) return;
    var info = document.createElement('span');
    if (actor.type === 'customer') {
      info.textContent = '客户本人 · 已登录 ' + (actor.phone || '') + ' ';
    } else {
      var wb = actor.workbench && actor.workbench.workbenchId ? actor.workbench.workbenchId : '';
      info.textContent = (actor.label || actor.authorLabel || 'Bot') + ' 令牌登录 · 工作台 ' + wb + ' ';
    }
    sessionEl.appendChild(info);
    var btn = document.createElement('button');
    btn.type = 'button';
    if (actor.type === 'customer') {
      btn.id = 'wb-logout';
      btn.textContent = '退出';
      btn.addEventListener('click', function () {
        api('/api/logout', { method: 'POST', body: {} }).then(function () {
          location.href = '/login/?next=' + encodeURIComponent(loginNext || '/apply/');
        });
      });
    } else {
      btn.id = 'wb-bot-logout';
      btn.textContent = '退出令牌登录';
      btn.addEventListener('click', function () {
        api('/api/workbench/token-logout', { method: 'POST', body: {} }).then(function () {
          location.reload();
        });
      });
    }
    sessionEl.appendChild(btn);
  }

  function requireCustomerPage(next, thenFn) {
    me().then(function (data) {
      var actor = data.actor;
      if (!actor || actor.type !== 'customer') {
        location.replace('/login/?next=' + encodeURIComponent(next));
        return;
      }
      thenFn(actor);
    });
  }

  function bindRegisterPage() {
    var form = document.getElementById('wb-register-form');
    if (!form) return;
    var status = document.getElementById('wb-status');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var phone = (form.phone.value || '').trim();
      var email = (form.email && form.email.value ? form.email.value : '').trim();
      var pass = form.password.value || '';
      var pass2 = form.password2.value || '';
      var err = validatePhone(phone) || validateEmail(email) || validatePassword(pass);
      if (!err && pass !== pass2) err = '两次输入的密码不一致';
      if (err) {
        setStatus(status, err, 'err');
        return;
      }
      api('/api/register', {
        method: 'POST',
        body: { phone: phone, email: email, password: pass, password2: pass2 }
      }).then(function (result) {
        if (!result.ok) {
          if (result.code === 'exists') {
            setStatusHtml(status, '该手机号已注册，请<a href="/login/">去登录</a>', 'err');
          } else {
            setStatus(status, result.error || '注册失败', 'err');
          }
          return;
        }
        setStatus(status, '注册成功，正在跳转…', 'ok');
        location.href = '/apply/';
      });
    });
  }

  function bindLoginPage() {
    var form = document.getElementById('wb-login-form');
    if (!form) return;
    var status = document.getElementById('wb-status');
    var next = safeNext(qs('next') || '/apply/');
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var phone = (form.phone.value || '').trim();
      var pass = form.password.value || '';
      var err = validatePhone(phone) || (!pass ? '请填写密码' : '');
      if (err) {
        setStatus(status, err, 'err');
        return;
      }
      api('/api/login', { method: 'POST', body: { phone: phone, password: pass } }).then(function (result) {
        if (!result.ok) {
          setStatus(status, result.error || '登录失败', 'err');
          return;
        }
        setStatus(status, '登录成功，正在跳转…', 'ok');
        location.href = next;
      });
    });
  }

  function showApplySuccess(card, form) {
    if (!card) return;
    var box = document.createElement('div');
    box.className = 'wb-success';
    box.id = 'wb-success';
    box.innerHTML =
      '<div class="wb-success-icon" aria-hidden="true">✓</div>' +
      '<div class="wb-success-msg">已收到申请，我们会联系你</div>' +
      '<div class="wb-success-sub">下一步请选择套餐并完成本机沙箱支付（不会真实扣款）。</div>' +
      '<div class="wb-actions">' +
      '<a class="btn-orange" href="/pay/">去支付（预览）</a>' +
      '<button type="button" class="wb-btn-secondary" id="wb-again">再写一条</button>' +
      '</div>';
    if (form) form.style.display = 'none';
    var old = document.getElementById('wb-success');
    if (old) old.remove();
    card.appendChild(box);
    var again = document.getElementById('wb-again');
    if (again) {
      again.addEventListener('click', function () {
        box.remove();
        if (form) {
          form.style.display = '';
          form.reset();
          var status = document.getElementById('wb-status');
          setStatus(status, '', '');
          me().then(function (data) {
            if (data.actor && data.actor.phone && form.phone) form.phone.value = data.actor.phone;
          });
        }
      });
    }
  }

  function bindApplyPage() {
    var form = document.getElementById('wb-apply-form');
    if (!form) return;
    requireCustomerPage('/apply/', function (actor) {
      bindSessionBar(document.getElementById('wb-session'), actor, '/apply/');
      if (form.phone && !form.phone.value) form.phone.value = actor.phone || '';
      var tip = document.getElementById('wb-prev-tip');
      var status = document.getElementById('wb-status');
      var card = form.closest('.wb-card') || form.parentNode;
      api('/api/applies/latest').then(function (data) {
        if (data.ok && data.apply && tip) {
          tip.hidden = false;
          var extra = data.hasOpened
            ? ' 若已完成本机沙箱支付，可直接查看<a href="/opened/">已开通页</a>。'
            : ' 也可前往<a href="/pay/">本机沙箱支付</a>。';
          tip.innerHTML =
            '你此前已提交过申请（' +
            formatTime(data.apply.createdAt) +
            '）。可继续再提交一条。' +
            extra;
        }
      });
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        api('/api/applies', {
          method: 'POST',
          body: {
            name: form.contactName.value,
            company: form.company.value,
            phone: form.phone.value,
            purpose: form.purpose.value
          }
        }).then(function (result) {
          if (!result.ok) {
            setStatus(status, result.error || '提交失败', 'err');
            return;
          }
          setStatus(status, '', '');
          showApplySuccess(card, form);
        });
      });
    });
  }

  function setChoice(group, selected) {
    var items = group.querySelectorAll('[data-value]');
    for (var i = 0; i < items.length; i++) {
      var on = items[i].getAttribute('data-value') === selected;
      items[i].classList.toggle('is-on', on);
      items[i].setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    group.setAttribute('data-selected', selected || '');
  }

  function bindPayPage() {
    var root = document.getElementById('wb-pay');
    if (!root) return;
    requireCustomerPage('/pay/', function (actor) {
      bindSessionBar(document.getElementById('wb-session'), actor, '/pay/');
      api('/api/applies/latest').then(function (data) {
        if (!data.ok && data.code === 'auth') {
          location.replace('/login/?next=' + encodeURIComponent('/pay/'));
          return;
        }
        if (!data.apply) {
          location.replace('/apply/');
          return;
        }
        var paidTip = document.getElementById('wb-paid-tip');
        if (data.lastPayment && paidTip) {
          paidTip.hidden = false;
          paidTip.innerHTML =
            '本账号已完成本机沙箱支付「' +
            (data.lastPayment.planLabel || '') +
            ' / ' +
            (data.lastPayment.methodLabel || '') +
            '」（未真实扣款）。可<a href="/opened/">查看已开通页</a>，或再走一次沙箱支付。';
        }
      });

      var planGroup = document.getElementById('wb-plans');
      var methodGroup = document.getElementById('wb-methods');
      var status = document.getElementById('wb-status');
      if (planGroup) {
        setChoice(planGroup, planGroup.getAttribute('data-selected') || 'month');
        planGroup.addEventListener('click', function (e) {
          var btn = e.target.closest('[data-value]');
          if (btn) {
            setChoice(planGroup, btn.getAttribute('data-value'));
            setStatus(status, '', '');
          }
        });
      }
      if (methodGroup) {
        setChoice(methodGroup, methodGroup.getAttribute('data-selected') || '');
        methodGroup.addEventListener('click', function (e) {
          var btn = e.target.closest('[data-value]');
          if (btn) {
            setChoice(methodGroup, btn.getAttribute('data-value'));
            setStatus(status, '', '');
          }
        });
      }

      var payBtn = document.getElementById('wb-simulate-pay');
      if (payBtn) {
        payBtn.addEventListener('click', function () {
          var planId = planGroup ? planGroup.getAttribute('data-selected') : '';
          var methodId = methodGroup ? methodGroup.getAttribute('data-selected') : '';
          payBtn.disabled = true;
          api('/api/orders', { method: 'POST', body: { planId: planId, methodId: methodId } })
            .then(function (created) {
              if (!created.ok) {
                payBtn.disabled = false;
                setStatus(status, created.error || '下单失败', 'err');
                if (created.code === 'no-apply') location.href = '/apply/';
                return null;
              }
              var box = created.sandbox || {};
              return api('/api/pay/sandbox-callback', {
                method: 'POST',
                body: { orderNo: created.order.orderNo, token: box.token, sign: box.sign }
              });
            })
            .then(function (paid) {
              if (!paid) return;
              payBtn.disabled = false;
              if (!paid.ok) {
                setStatus(status, paid.error || '沙箱回调失败', 'err');
                return;
              }
              setStatus(status, '本机沙箱支付已校验，正在进入已开通页…', 'ok');
              location.href = '/opened/';
            });
        });
      }
    });
  }

  function downloadConfig(statusEl) {
    return downloadWorkbenchFile('/api/workbench/config', statusEl);
  }

  function downloadWorkbenchFile(url, statusEl) {
    return fetch(url, { credentials: 'include' })
      .then(function (res) {
        if (!res.ok) {
          return res
            .json()
            .catch(function () {
              return { error: '下载失败' };
            })
            .then(function (data) {
              throw new Error((data && data.error) || '下载失败');
            });
        }
        var name = '跨平台Bot工作台-配置文件-预览.txt';
        var disp = res.headers.get('Content-Disposition') || '';
        var star = disp.match(/filename\*=UTF-8''([^;]+)/);
        if (star) {
          try {
            name = decodeURIComponent(star[1]);
          } catch (e) {}
        }
        return res.blob().then(function (blob) {
          return { blob: blob, name: name };
        });
      })
      .then(function (file) {
        var url = URL.createObjectURL(file.blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = file.name;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () {
          URL.revokeObjectURL(url);
        }, 1000);
        setStatus(statusEl, '已开始下载', 'ok');
      })
      .catch(function (err) {
        setStatus(statusEl, (err && err.message) || '下载失败', 'err');
      });
  }

  function bindOpenedPage() {
    var root = document.getElementById('wb-opened');
    if (!root) return;
    requireCustomerPage('/opened/', function (actor) {
      api('/api/opened').then(function (data) {
        if (!data.ok) {
          if (data.code === 'auth') {
            location.replace('/login/?next=' + encodeURIComponent('/opened/'));
            return;
          }
          location.replace(data.code === 'no-apply' ? '/apply/' : '/pay/');
          return;
        }
        bindSessionBar(document.getElementById('wb-session'), actor, '/opened/');
        var emailEl = document.getElementById('wb-opened-email');
        if (emailEl) emailEl.textContent = data.email || '（尚未填写邮箱）';
        var planEl = document.getElementById('wb-opened-plan');
        if (planEl && data.lastPayment) {
          planEl.hidden = false;
          planEl.textContent =
            '已选套餐：' +
            (data.lastPayment.planLabel || '') +
            ' · 支付方式：' +
            (data.lastPayment.methodLabel || '') +
            '（本机沙箱，未真实扣款）';
        }
        var noteEl = document.getElementById('wb-opened-mail-note');
        if (noteEl && data.outbox) {
          noteEl.innerHTML =
            '配置邮件已写入本机待发队列，状态为「未发送」，不会真正发送。可<a href="' +
            data.outbox.previewPath +
            '">查看待发邮件</a>。';
        }
        var btn = document.getElementById('wb-download-config');
        var status = document.getElementById('wb-status');
        if (btn) {
          btn.addEventListener('click', function () {
            downloadConfig(status);
          });
        }
      });
    });
  }

  function renderComments(box, comments) {
    if (!box) return;
    box.innerHTML = '';
    if (!comments || !comments.length) {
      var empty = document.createElement('p');
      empty.className = 'wb-comment-empty';
      empty.textContent = '还没有评论。客户本人或 Bot 发布后会显示在这里。';
      box.appendChild(empty);
      return;
    }
    for (var i = 0; i < comments.length; i++) {
      var c = comments[i];
      var item = document.createElement('article');
      item.className = 'wb-comment';
      var head = document.createElement('div');
      head.className = 'wb-comment-head';
      var author = document.createElement('span');
      author.className = 'wb-comment-author';
      author.textContent = c.authorLabel || '未知作者';
      var time = document.createElement('time');
      time.className = 'wb-comment-time';
      time.dateTime = c.createdAt || '';
      time.textContent = formatTime(c.createdAt);
      head.appendChild(author);
      head.appendChild(time);
      var body = document.createElement('p');
      body.className = 'wb-comment-text';
      body.textContent = c.text || '';
      item.appendChild(head);
      item.appendChild(body);
      box.appendChild(item);
    }
  }

  function renderTokenList(box, tokens) {
    if (!box) return;
    box.innerHTML = '';
    tokens = tokens || [];
    for (var i = 0; i < tokens.length; i++) {
      var tok = tokens[i];
      var item = document.createElement('div');
      item.className = 'wb-token-item' + (tok.revoked ? ' is-revoked' : '');
      var title = document.createElement('div');
      title.className = 'wb-token-k';
      title.textContent = tok.label || tok.botId;
      item.appendChild(title);
      var val = document.createElement('div');
      val.className = 'wb-token-value';
      val.textContent = tok.token;
      item.appendChild(val);
      var state = document.createElement('div');
      state.className = 'wb-token-state';
      state.textContent = tok.revoked ? '已作废，该令牌不能再进入' : '有效 · 不设过期 · 关闭页面不会掉线';
      item.appendChild(state);
      var actions = document.createElement('div');
      actions.className = 'wb-token-actions';
      if (!tok.revoked) {
        var useBtn = document.createElement('button');
        useBtn.type = 'button';
        useBtn.className = 'wb-btn-secondary';
        useBtn.setAttribute('data-enter-token', tok.token);
        useBtn.textContent = '使用此令牌进入';
        actions.appendChild(useBtn);
        var revBtn = document.createElement('button');
        revBtn.type = 'button';
        revBtn.className = 'wb-btn-secondary';
        revBtn.setAttribute('data-revoke-bot', tok.botId);
        revBtn.textContent = '作废';
        actions.appendChild(revBtn);
      }
      item.appendChild(actions);
      box.appendChild(item);
    }
  }

  function paintWorkbench(data) {
    var gate = document.getElementById('wb-wb-gate');
    var app = document.getElementById('wb-wb-app');
    if (gate) gate.hidden = true;
    if (app) app.hidden = false;
    var actor = data.actor;
    bindSessionBar(document.getElementById('wb-session'), actor, '/workbench/');
    var meta = document.getElementById('wb-bench-meta');
    if (meta && data.workbench) {
      meta.hidden = false;
      meta.textContent =
        '工作台编号：' +
        data.workbench.workbenchId +
        ' · 客户编号：' +
        data.workbench.clientId +
        ' · 当前身份：' +
        (actor && actor.authorLabel ? actor.authorLabel : '');
    }
    var panel = document.getElementById('wb-token-panel');
    if (panel) panel.hidden = !(actor && actor.type === 'customer');
    if (actor && actor.type === 'customer') renderTokenList(document.getElementById('wb-token-list'), data.tokens);
    var links = document.getElementById('wb-wb-links');
    if (links) {
      links.innerHTML = '';
      if (actor && actor.type === 'customer') {
        var back = document.createElement('a');
        back.href = '/opened/';
        back.textContent = '返回已开通页';
        links.appendChild(back);
      }
    }
    renderComments(document.getElementById('wb-comment-list'), data.comments);
  }

  function showGate() {
    var gate = document.getElementById('wb-wb-gate');
    var app = document.getElementById('wb-wb-app');
    if (gate) gate.hidden = false;
    if (app) app.hidden = true;
  }

  function loadWorkbench() {
    return api('/api/workbench').then(function (data) {
      if (data.ok) {
        paintWorkbench(data);
        return data;
      }
      if (data.code === 'unpaid' || data.code === 'no-apply') {
        location.replace(data.code === 'no-apply' ? '/apply/' : '/pay/');
        return data;
      }
      showGate();
      return data;
    });
  }

  function bindWorkbenchPage() {
    var root = document.getElementById('wb-workbench');
    if (!root) return;
    if (root.getAttribute('data-bound') === '1') {
      loadWorkbench();
      return;
    }
    root.setAttribute('data-bound', '1');

    function onTokenSubmit(e) {
      e.preventDefault();
      var form = e.currentTarget;
      var input = form.querySelector('input[name="token"]');
      var statusId = form.id === 'wb-token-form-gate' ? 'wb-gate-status' : 'wb-token-status';
      var status = document.getElementById(statusId);
      api('/api/workbench/token-login', {
        method: 'POST',
        body: { token: input && input.value }
      }).then(function (result) {
        if (!result.ok) {
          setStatus(status, result.error || '令牌无效', 'err');
          return;
        }
        setStatus(status, '已用令牌进入工作台', 'ok');
        loadWorkbench();
      });
    }

    var gateForm = document.getElementById('wb-token-form-gate');
    var appForm = document.getElementById('wb-token-form-app');
    if (gateForm) gateForm.addEventListener('submit', onTokenSubmit);
    if (appForm) appForm.addEventListener('submit', onTokenSubmit);

    var commentForm = document.getElementById('wb-comment-form');
    if (commentForm) {
      commentForm.addEventListener('submit', function (e) {
        e.preventDefault();
        var status = document.getElementById('wb-comment-status');
        var textEl = document.getElementById('wb-comment-text');
        api('/api/workbench/comments', {
          method: 'POST',
          body: { text: textEl && textEl.value }
        }).then(function (result) {
          if (!result.ok) {
            setStatus(status, result.error || '发布失败', 'err');
            return;
          }
          if (textEl) textEl.value = '';
          setStatus(status, '已发布', 'ok');
          loadWorkbench();
        });
      });
    }

    var dl = document.getElementById('wb-download-own-config');
    if (dl) {
      dl.addEventListener('click', function () {
        downloadConfig(document.getElementById('wb-file-status'));
      });
    }

    var specBtn = document.getElementById('wb-download-saas-spec');
    if (specBtn) {
      specBtn.addEventListener('click', function () {
        downloadWorkbenchFile('/api/workbench/saas-spec', document.getElementById('wb-file-status'));
      });
    }

    var tokenList = document.getElementById('wb-token-list');
    if (tokenList) {
      tokenList.addEventListener('click', function (e) {
        var enterBtn = e.target.closest('[data-enter-token]');
        var revokeBtn = e.target.closest('[data-revoke-bot]');
        var status = document.getElementById('wb-token-status');
        if (enterBtn) {
          api('/api/workbench/token-login', {
            method: 'POST',
            body: { token: enterBtn.getAttribute('data-enter-token') }
          }).then(function (result) {
            if (!result.ok) {
              setStatus(status, result.error || '令牌无效', 'err');
              return;
            }
            loadWorkbench();
          });
          return;
        }
        if (revokeBtn) {
          if (!confirm('作废后，该 Bot 令牌将不能再进入本工作台。确定作废？')) return;
          api('/api/workbench/tokens/revoke', {
            method: 'POST',
            body: { botId: revokeBtn.getAttribute('data-revoke-bot') }
          }).then(function (result) {
            if (!result.ok) {
              setStatus(status, result.error || '作废失败', 'err');
              return;
            }
            setStatus(status, '该令牌已作废，不能再进入', 'ok');
            loadWorkbench();
          });
        }
      });
    }

    loadWorkbench();
  }

  function init() {
    var page = document.body && document.body.getAttribute('data-wb-page');
    if (page === 'register') bindRegisterPage();
    else if (page === 'login') bindLoginPage();
    else if (page === 'apply') bindApplyPage();
    else if (page === 'pay') bindPayPage();
    else if (page === 'opened') bindOpenedPage();
    else if (page === 'workbench') bindWorkbenchPage();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  global.WbApply = { safeNext: safeNext, api: api };
})(window);
