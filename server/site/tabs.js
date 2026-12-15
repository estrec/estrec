// Tool tabs: each [role=tablist] switches its own panes; the tool picked (by its name) is
// remembered and picked in every tab group on the page, and on the next visit
(function () {
  var KEY = 'estrec-tool';
  var lists = Array.prototype.slice.call(document.querySelectorAll('[role=tablist]'));
  function tabsOf(list) { return Array.prototype.slice.call(list.querySelectorAll('[role=tab]')); }
  function select(list, tab, focus) {
    tabsOf(list).forEach(function (t) {
      var on = t === tab;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    });
    if (focus) tab.focus();
  }
  function pickByName(name, except) {
    lists.forEach(function (list) {
      if (list === except) return;
      var t = tabsOf(list).filter(function (x) { return x.textContent.trim() === name; })[0];
      if (t) select(list, t, false);
    });
  }
  function choose(list, tab, focus) {
    select(list, tab, focus);
    var name = tab.textContent.trim();
    pickByName(name, list);
    try { localStorage.setItem(KEY, name); } catch (e) {}
  }
  lists.forEach(function (list) {
    var tabs = tabsOf(list);
    tabs.forEach(function (t, i) {
      t.addEventListener('click', function () { choose(list, t, false); });
      t.addEventListener('keydown', function (e) {
        var k = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (k) { e.preventDefault(); choose(list, tabs[(i + k + tabs.length) % tabs.length], true); }
      });
    });
    select(list, tabs[0], false);
  });
  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  // earlier visits stored the tab's id (tab-python, ...)
  if (saved && /^tab-/.test(saved)) {
    var old = document.getElementById(saved);
    saved = old ? old.textContent.trim() : null;
  }
  if (saved) pickByName(saved, null);
})();
