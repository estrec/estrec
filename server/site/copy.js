// A Copy button on every code block: copies the block's text, then says so for 1.5 s
(function () {
  Array.prototype.forEach.call(document.querySelectorAll('main pre'), function (pre) {
    var box = document.createElement('div');
    box.className = 'code';
    pre.parentNode.insertBefore(box, pre);
    box.appendChild(pre);
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'copy';
    btn.textContent = 'Copy';
    btn.setAttribute('aria-label', 'Copy code');
    box.appendChild(btn);
    btn.addEventListener('click', function () {
      var text = pre.textContent;
      var done = function (ok) {
        btn.textContent = ok ? 'Copied' : 'Select and copy';
        setTimeout(function () { btn.textContent = 'Copy'; }, 1500);
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
      } else {
        var r = document.createRange(); r.selectNodeContents(pre);
        var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
        var ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
        sel.removeAllRanges(); done(ok);
      }
    });
  });
})();
