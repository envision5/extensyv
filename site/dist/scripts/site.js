// Extensyv marketing — behaviour.
// Four things only: the hero's orchestrated moment, the entrance of the
// "what it replaces" cards, the mobile drawer, and the time-back calculator.
// Nothing else moves.

(function () {
  'use strict';

  var root = document.documentElement;
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------------------------------------------------------------- hero
     The week strikes itself through, then the card is already waiting.
     Without JS the page renders in its final state: .js-anim is never added,
     so the cut blocks stay struck and the card stays visible. */

  var cuts = Array.prototype.slice.call(document.querySelectorAll('.cal__block--cut'));
  var card = document.querySelector('.stage__card');

  if (cuts.length && card && !reduced) {
    root.classList.add('js-anim');
    var step = 70;
    cuts.forEach(function (el, i) {
      window.setTimeout(function () {
        el.classList.add('is-cut');
      }, 420 + i * step);
    });
    window.setTimeout(
      function () {
        card.classList.add('is-in');
      },
      420 + cuts.length * step + 120
    );
  }

  /* ------------------------------------------------------ what it replaces
     A showcase of the meetings Extensyv replaces, as an ARIA tablist.

     The tabs work with no animation at all: click, arrow keys, Home and End
     switch the panel, and that is also how it behaves under reduced motion.
     Anime.js (a tree-shaken, same-origin build in scripts/vendor) is fetched
     only when this section exists and motion is allowed. It adds three
     things: the struck meeting and the replacement assembling, a progress
     line that autoplays through the list until the visitor takes over, and
     two tickers. The hiding class (.js-swap) is added after the library has
     loaded, so a failed load can never leave the section empty. */

  var swap = document.querySelector('[data-swap]');
  var A = null; // the animation library, once loaded

  function initSwap() {
    var tabs = Array.prototype.slice.call(swap.querySelectorAll('[role="tab"]'));
    var panels = tabs.map(function (t) {
      return document.getElementById(t.getAttribute('aria-controls'));
    });
    var current = 0;
    var autoplay = false;
    var inView = false;
    var hovering = false;
    var prog = null;
    var DWELL = 7000;

    swap.classList.add('is-live');

    function clearProgress() {
      if (prog) {
        prog.pause();
        prog = null;
      }
      tabs.forEach(function (t) {
        t.querySelector('.swap__prog').style.transform = '';
      });
    }

    function startProgress() {
      clearProgress();
      if (!A || !autoplay) return;
      var bar = tabs[current].querySelector('.swap__prog');
      prog = A.animate(bar, {
        scaleX: [0, 1],
        duration: DWELL,
        ease: 'linear',
        onComplete: function () {
          choose((current + 1) % tabs.length, false);
        },
      });
      if (!inView || hovering) prog.pause();
    }

    function playPanel(panel, tab) {
      var strike = panel.querySelector('.swap__strike');
      var steps = panel.querySelectorAll('[data-step]');
      var meters = panel.querySelectorAll('.art__meter i');
      var count = panel.querySelector('[data-count]');
      var target = parseFloat(count.getAttribute('data-count'));
      var tally = { v: 0 };

      A.animate(panel.querySelector('.swap__was'), { opacity: [0, 1], translateY: [-8, 0], duration: 380, ease: 'outQuad' });
      A.animate(strike, { scaleX: [0, 1], duration: 520, delay: 380, ease: 'inOutQuad' });
      A.animate(panel.querySelector('.swap__what'), { opacity: [1, 0.45], duration: 400, delay: 520 });
      A.animate(tally, {
        v: target,
        duration: 900,
        delay: 380,
        ease: 'outQuad',
        onUpdate: function () {
          count.textContent = String(Math.round(tally.v));
        },
      });
      A.animate(steps, {
        opacity: [0, 1],
        translateY: [14, 0],
        duration: 650,
        ease: 'outExpo',
        delay: A.stagger(85, { start: 760 }),
      });
      if (meters.length) {
        A.animate(meters, {
          scaleX: [0, 1],
          duration: 800,
          ease: 'outExpo',
          delay: A.stagger(85, { start: 900 }),
        });
      }
      A.animate(tab.querySelector('.swap__d'), { opacity: [0, 1], translateY: [6, 0], duration: 500, ease: 'outQuad' });
    }

    function choose(i, byUser) {
      if (byUser) autoplay = false; // the visitor is in charge from here on
      var changed = i !== current;
      current = i;
      tabs.forEach(function (t, k) {
        var on = k === i;
        t.setAttribute('aria-selected', String(on));
        t.setAttribute('tabindex', on ? '0' : '-1');
        panels[k].hidden = !on;
      });
      // When the list is a swipeable row of pills, keep the active one in view.
      // Scroll the row itself so the page never jumps.
      var row = tabs[i].parentNode;
      if (row.scrollWidth > row.clientWidth) {
        row.scrollTo({ left: tabs[i].offsetLeft - (row.clientWidth - tabs[i].offsetWidth) / 2, behavior: 'smooth' });
      }
      if (A && (changed || byUser)) playPanel(panels[i], tabs[i]);
      startProgress();
    }

    tabs.forEach(function (tab, i) {
      tab.addEventListener('click', function () {
        choose(i, true);
      });
      tab.addEventListener('keydown', function (e) {
        var k = e.key;
        var next = null;
        if (k === 'ArrowDown' || k === 'ArrowRight') next = (i + 1) % tabs.length;
        else if (k === 'ArrowUp' || k === 'ArrowLeft') next = (i - 1 + tabs.length) % tabs.length;
        else if (k === 'Home') next = 0;
        else if (k === 'End') next = tabs.length - 1;
        if (next === null) return;
        e.preventDefault();
        choose(next, true);
        tabs[next].focus();
      });
    });

    // Pause the autoplay while the pointer or focus is inside, and whenever
    // the section is off screen. Resuming never restarts the line.
    function sync() {
      if (!prog) return;
      if (inView && !hovering) prog.resume();
      else prog.pause();
    }
    swap.addEventListener('mouseenter', function () {
      hovering = true;
      sync();
    });
    swap.addEventListener('mouseleave', function () {
      hovering = false;
      sync();
    });
    swap.addEventListener('focusin', function () {
      hovering = true;
      sync();
    });
    swap.addEventListener('focusout', function () {
      hovering = false;
      sync();
    });

    return {
      enhance: function () {
        root.classList.add('js-swap');
        var started = false;
        new IntersectionObserver(
          function (entries) {
            inView = entries[0].isIntersecting;
            if (inView && !started) {
              started = true;
              autoplay = true;
              playPanel(panels[current], tabs[current]);
              startProgress();
            }
            sync();
          },
          { threshold: 0.4 }
        ).observe(swap);
      },
    };
  }

  function initTickers() {
    var more = document.querySelector('[data-more]');
    if (!more) return;
    var top = more.querySelector('.rmore__top');

    new IntersectionObserver(
      function (entries, io) {
        if (!entries[0].isIntersecting) return;
        io.disconnect();
        A.animate(top, { opacity: [0, 1], translateY: [16, 0], duration: 800, ease: 'outExpo' });
      },
      { threshold: 0.25 }
    ).observe(more);

    Array.prototype.forEach.call(more.querySelectorAll('[data-track]'), function (track) {
      var n = track.children.length;
      for (var i = 0; i < n; i++) {
        var copy = track.children[i].cloneNode(true);
        copy.setAttribute('aria-hidden', 'true');
        track.appendChild(copy);
      }
      track.classList.add('is-ticker');
      // One loop is the distance from the first pill to its own copy.
      var dist = track.children[n].offsetLeft - track.children[0].offsetLeft;
      var left = track.getAttribute('data-track') === 'left';
      var run = A.animate(track, {
        translateX: left ? [0, -dist] : [-dist, 0],
        duration: dist * 38,
        ease: 'linear',
        loop: true,
      });
      track.parentNode.addEventListener('mouseenter', function () {
        run.pause();
      });
      track.parentNode.addEventListener('mouseleave', function () {
        run.resume();
      });
    });
  }

  var swapApi = swap ? initSwap() : null;

  if (document.querySelector('[data-replace]') && !reduced && 'IntersectionObserver' in window) {
    var lib = document.createElement('script');
    lib.src = 'scripts/vendor/anime.min.js';
    lib.onload = function () {
      if (!(window.anime && window.anime.createTimeline)) return;
      A = window.anime;
      if (swapApi) swapApi.enhance();
      initTickers();
    };
    document.head.appendChild(lib);
  }

  /* --------------------------------------------------------------- drawer */

  var burger = document.querySelector('.nav__burger');
  var drawer = document.getElementById('nav-drawer');

  if (burger && drawer) {
    burger.addEventListener('click', function () {
      var open = drawer.getAttribute('data-open') === 'true';
      drawer.setAttribute('data-open', String(!open));
      burger.setAttribute('aria-expanded', String(!open));
    });

    drawer.addEventListener('click', function (e) {
      if (e.target.closest('a')) {
        drawer.setAttribute('data-open', 'false');
        burger.setAttribute('aria-expanded', 'false');
      }
    });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && drawer.getAttribute('data-open') === 'true') {
        drawer.setAttribute('data-open', 'false');
        burger.setAttribute('aria-expanded', 'false');
        burger.focus();
      }
    });
  }

  /* ---------------------------------------------------------- calculator
     Every assumption is on the page and can be changed, and the number
     changes. Model, per person per week:

       decision meetings  = meetings x share
       hours in them      = decision meetings x minutes / 60
       your own time back = decision meetings x 5 min   (write the mandate,
                                                          answer the card)
       net                = hours in them - your own time

     45 working weeks a year, 40 hours a week = 1,800 hours per full-time year. */

  var calc = document.querySelector('[data-calc]');
  if (!calc) return;

  var WEEKS = 45;
  var HOURS_PER_FTE = 1800;
  var OWN_MINUTES = 5;

  var inputs = {
    meetings: calc.querySelector('[data-in="meetings"]'),
    minutes: calc.querySelector('[data-in="minutes"]'),
    share: calc.querySelector('[data-in="share"]'),
    people: calc.querySelector('[data-in="people"]'),
  };
  var echoes = {
    meetings: calc.querySelector('[data-out="meetings"]'),
    minutes: calc.querySelector('[data-out="minutes"]'),
    share: calc.querySelector('[data-out="share"]'),
    people: calc.querySelector('[data-out="people"]'),
  };
  var results = {
    hours: calc.querySelector('[data-res="hours"]'),
    weeks: calc.querySelector('[data-res="weeks"]'),
    decision: calc.querySelector('[data-res="decision"]'),
    inRoom: calc.querySelector('[data-res="inRoom"]'),
    own: calc.querySelector('[data-res="own"]'),
    net: calc.querySelector('[data-res="net"]'),
    org: calc.querySelector('[data-res="org"]'),
    fte: calc.querySelector('[data-res="fte"]'),
  };

  function num(el, fallback) {
    var v = parseFloat(el && el.value);
    return isNaN(v) ? fallback : v;
  }

  function fmt(n, digits) {
    return n.toLocaleString('en-US', {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function update() {
    var meetings = num(inputs.meetings, 12);
    var minutes = num(inputs.minutes, 45);
    var share = num(inputs.share, 50) / 100;
    var people = num(inputs.people, 200);

    var decision = meetings * share;
    var inRoom = (decision * minutes) / 60;
    var own = (decision * OWN_MINUTES) / 60;
    var net = Math.max(0, inRoom - own);

    var perPersonYear = net * WEEKS;
    var orgYear = perPersonYear * people;
    var fte = orgYear / HOURS_PER_FTE;

    if (echoes.meetings) echoes.meetings.textContent = fmt(meetings, 0);
    if (echoes.minutes) echoes.minutes.textContent = fmt(minutes, 0) + ' min';
    if (echoes.share) echoes.share.textContent = fmt(share * 100, 0) + '%';
    if (echoes.people) echoes.people.textContent = fmt(people, 0);

    if (results.hours) results.hours.textContent = fmt(perPersonYear, 0);
    if (results.weeks) results.weeks.textContent = fmt(perPersonYear / 40, 1);
    if (results.decision) results.decision.textContent = fmt(decision, 1);
    if (results.inRoom) results.inRoom.textContent = fmt(inRoom, 1) + ' h';
    if (results.own) results.own.textContent = '\u2212' + fmt(own, 1) + ' h';
    if (results.net) results.net.textContent = fmt(net, 1) + ' h';
    if (results.org) results.org.textContent = fmt(orgYear, 0) + ' h';
    if (results.fte) results.fte.textContent = fmt(fte, 0);
  }

  Object.keys(inputs).forEach(function (k) {
    if (inputs[k]) inputs[k].addEventListener('input', update);
  });
  update();
})();
