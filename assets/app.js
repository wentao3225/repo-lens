/* RepoLens report interactions — vanilla JS, no dependencies. */
(function () {
  'use strict';
  var root = document.documentElement;

  function init() {
    root.classList.add('js');

    // ---- Theme toggle -------------------------------------------------
    var themeBtn = document.getElementById('themeToggle');
    var themeLabel = document.getElementById('themeLabel');
    var storageKey = 'repolens-theme';
    function currentTheme() {
      return root.dataset.theme === 'dark' ? 'dark' : 'light';
    }
    function paintThemeButton() {
      if (!themeBtn || !themeLabel) return;
      var isDark = currentTheme() === 'dark';
      themeLabel.textContent = isDark ? '浅色' : '深色';
      themeBtn.setAttribute('aria-label', isDark ? '切换到浅色主题' : '切换到深色主题');
      themeBtn.setAttribute('aria-pressed', isDark ? 'true' : 'false');
    }
    if (themeBtn) {
      paintThemeButton();
      themeBtn.addEventListener('click', function () {
        var next = currentTheme() === 'dark' ? 'light' : 'dark';
        root.dataset.theme = next;
        try { localStorage.setItem(storageKey, next); } catch (e) { /* file:// or private mode */ }
        paintThemeButton();
      });
    }

    // ---- Print --------------------------------------------------------
    var printBtn = document.getElementById('printBtn');
    if (printBtn) {
      printBtn.addEventListener('click', function () { window.print(); });
    }

    // ---- Scroll progress, back-to-top, active TOC ----------------------
    var progress = document.getElementById('readProgress');
    var toTop = document.getElementById('toTop');
    var sections = Array.prototype.slice.call(document.querySelectorAll('main section[id]'));
    var tocLinks = Array.prototype.slice.call(document.querySelectorAll('.toc a[href^="#"]'));
    var ticking = false;

    function updateScrollUI() {
      ticking = false;
      var doc = document.documentElement;
      var max = doc.scrollHeight - window.innerHeight;
      var y = window.scrollY || doc.scrollTop || 0;
      if (progress) {
        progress.style.width = (max > 0 ? Math.min(100, Math.max(0, (y / max) * 100)) : 0) + '%';
      }
      if (toTop) {
        toTop.classList.toggle('show', y > 520);
      }
      var activeId = '';
      for (var i = 0; i < sections.length; i++) {
        var top = sections[i].getBoundingClientRect().top;
        if (top <= 150) activeId = sections[i].id;
        else break;
      }
      if (!activeId && sections.length) activeId = sections[0].id;
      for (var j = 0; j < tocLinks.length; j++) {
        var isActive = tocLinks[j].getAttribute('href') === '#' + activeId;
        tocLinks[j].classList.toggle('is-active', isActive);
        if (isActive) tocLinks[j].setAttribute('aria-current', 'true');
        else tocLinks[j].removeAttribute('aria-current');
      }
    }
    function onScroll() {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(updateScrollUI);
      }
    }
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onScroll);
    updateScrollUI();

    if (toTop) {
      toTop.addEventListener('click', function () {
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
    }

    // ---- Reveal sections on scroll -------------------------------------
    var reveals = Array.prototype.slice.call(document.querySelectorAll('.reveal'));
    if ('IntersectionObserver' in window) {
      var revealObserver = new IntersectionObserver(function (entries, observer) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('in');
            observer.unobserve(entry.target);
          }
        });
      }, { rootMargin: '0px 0px -36px 0px', threshold: 0.03 });
      reveals.forEach(function (el) { revealObserver.observe(el); });
    } else {
      reveals.forEach(function (el) { el.classList.add('in'); });
    }

    // ---- Copy buttons for command blocks -------------------------------
    function legacyCopy(text) {
      var area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.top = '-1000px';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      document.body.removeChild(area);
      return ok;
    }
    function flash(btn, text) {
      var original = btn.getAttribute('data-label') || btn.textContent;
      btn.setAttribute('data-label', original);
      btn.textContent = text;
      window.setTimeout(function () { btn.textContent = original; }, 1600);
    }
    Array.prototype.forEach.call(document.querySelectorAll('.copy-btn'), function (btn) {
      btn.addEventListener('click', function () {
        var block = btn.closest('.code-block');
        var code = block ? block.querySelector('code') : null;
        var text = code ? code.textContent : '';
        if (!text) return;
        var done = function (ok) { flash(btn, ok ? '已复制' : '复制失败'); };
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(text).then(function () { done(true); }, function () {
            done(legacyCopy(text));
          });
        } else {
          done(legacyCopy(text));
        }
      });
    });
  }

  try {
    init();
  } catch (err) {
    // Never leave the report content hidden if an interaction fails.
    root.classList.remove('js');
    if (window.console && console.error) console.error('RepoLens UI init failed:', err);
  }
})();
