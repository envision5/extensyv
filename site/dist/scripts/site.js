// Extensyv marketing — behaviour.
// Three things only: the hero's single orchestrated moment, the mobile
// drawer, and the arithmetic calculator. Nothing else moves.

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
     The assumptions are on the page on purpose. Change them and the number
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
