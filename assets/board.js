
(function () {
  const KEY = "cpbb-public-board-v1";
  const MAX = 5 * 1024 * 1024;
  const t = window.BOARD_TEXT;

  function load() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return { comments: [], files: [] };
      const data = JSON.parse(raw);
      return {
        comments: Array.isArray(data.comments) ? data.comments : [],
        files: Array.isArray(data.files) ? data.files : [],
      };
    } catch (e) {
      return { comments: [], files: [] };
    }
  }
  function save(data) {
    localStorage.setItem(KEY, JSON.stringify(data));
  }
  function now() {
    return new Date().toLocaleString(t.locale, { hour12: false });
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
    });
  }

  const nameEl = document.getElementById("name");
  const bodyEl = document.getElementById("body");
  const fileEl = document.getElementById("file");
  const commentsEl = document.getElementById("comments");
  const filesEl = document.getElementById("files");
  const statusEl = document.getElementById("status");

  nameEl.value = localStorage.getItem("cpbb-public-name") || "";

  function render() {
    const data = load();
    if (!data.comments.length) {
      commentsEl.innerHTML = '<p class="empty">' + esc(t.noComments) + "</p>";
    } else {
      commentsEl.innerHTML = '<ul class="list">' + data.comments.map(function (c) {
        return '<li class="item"><div class="meta">' + esc(c.author) + " · " + esc(c.time) + '</div><div class="body">' + esc(c.body) + "</div></li>";
      }).join("") + "</ul>";
    }
    if (!data.files.length) {
      filesEl.innerHTML = '<p class="empty">' + esc(t.noFiles) + "</p>";
    } else {
      filesEl.innerHTML = '<ul class="list">' + data.files.map(function (f, i) {
        return '<li class="item"><div class="meta">' + esc(f.author) + " · " + esc(f.time) + '</div><div class="body">' + esc(f.name) + '</div><div class="row" style="margin-top:8px"><button type="button" class="secondary" data-dl="' + i + '">' + esc(t.download) + "</button></div></li>";
      }).join("") + "</ul>";
    }
  }

  document.getElementById("post").addEventListener("click", function () {
    const author = nameEl.value.trim() || t.anonymous;
    const body = bodyEl.value.trim();
    if (!body) { statusEl.textContent = t.needComment; return; }
    localStorage.setItem("cpbb-public-name", author);
    const data = load();
    data.comments.push({ author: author, body: body, time: now() });
    save(data);
    bodyEl.value = "";
    statusEl.textContent = t.posted;
    render();
  });

  fileEl.addEventListener("change", function () {
    const out = document.getElementById("filename");
    if (!out) return;
    out.textContent = fileEl.files && fileEl.files[0] ? fileEl.files[0].name : (document.documentElement.lang === "en" ? "No file chosen" : "未选择文件");
  });

  document.getElementById("upload").addEventListener("click", function () {
    const file = fileEl.files && fileEl.files[0];
    if (!file) { statusEl.textContent = t.needFile; return; }
    if (file.size > MAX) { statusEl.textContent = t.tooBig; return; }
    const author = nameEl.value.trim() || t.anonymous;
    localStorage.setItem("cpbb-public-name", author);
    const reader = new FileReader();
    reader.onload = function () {
      const data = load();
      data.files.push({ author: author, name: file.name, type: file.type || "application/octet-stream", time: now(), data: reader.result });
      try {
        save(data);
      } catch (e) {
        statusEl.textContent = t.storageFull;
        return;
      }
      fileEl.value = "";
      statusEl.textContent = t.uploaded;
      render();
    };
    reader.readAsDataURL(file);
  });

  filesEl.addEventListener("click", function (ev) {
    const btn = ev.target.closest("[data-dl]");
    if (!btn) return;
    const data = load();
    const f = data.files[Number(btn.getAttribute("data-dl"))];
    if (!f) return;
    const a = document.createElement("a");
    a.href = f.data;
    a.download = f.name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  });

  render();
})();
